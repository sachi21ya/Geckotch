"""Many trials in parallel, and shrinking a failing one (ADR-0018).

Trials run in threads under an asyncio.Semaphore: each trial is its own game process,
so the limit is how many games the machine runs well at once.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace

from core.explore.model import Move, Signature, Trial, TrialResult
from core.shrink.ddmin import ddmin

type RunTrial = Callable[[Trial], TrialResult]

SHRINK_MARGIN_FRAMES = 30  # keep running this long past where the failure showed


def run_batch(trials: Sequence[Trial], run: RunTrial, parallel: int) -> list[TrialResult]:
    """Run ``trials`` with at most ``parallel`` at once; results in the trials' order."""
    return run_parallel(trials, run, parallel)


def run_parallel[T, R](items: Sequence[T], run: Callable[[T], R], parallel: int) -> list[R]:
    """Call ``run`` on every item in threads, at most ``parallel`` at once, in order."""

    async def all_of() -> list[R]:
        gate = asyncio.Semaphore(parallel)

        async def one(item: T) -> R:
            async with gate:
                return await asyncio.to_thread(run, item)

        return list(await asyncio.gather(*(one(item) for item in items)))

    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(all_of())
    # Called from inside a running loop (an async caller): use a loop of our own.
    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, all_of()).result()


@dataclass(frozen=True)
class Shrunk:
    trial: Trial  # the smallest trial that still fails the same way
    runs: int  # trials run while shrinking


def shrink(failing: TrialResult, run: RunTrial, parallel: int) -> Shrunk:
    """Cut the moves after the failure, then ddmin the rest; same signature required."""
    target = failing.signature
    if target is None:
        raise ValueError("the trial did not fail")
    seen = failing.findings[0].frame or failing.trial.frames
    frames = min(failing.trial.frames, seen + SHRINK_MARGIN_FRAMES)
    runs = 0

    def candidate(moves: Sequence[Move]) -> Trial:
        return replace(failing.trial, moves=tuple(moves), frames=frames)

    def fails(candidates: list[list[Move]]) -> list[bool]:
        nonlocal runs
        runs += len(candidates)
        results = run_batch([candidate(moves) for moves in candidates], run, parallel)
        return [_same(result, target) for result in results]

    early = [move for move in failing.trial.moves if move.frame < seen]
    start = early if fails([early])[0] else list(failing.trial.moves)
    smallest = ddmin(start, fails)
    return Shrunk(candidate(smallest), runs)


def _same(result: TrialResult, target: Signature) -> bool:
    return any(Signature.of(finding) == target for finding in result.findings)
