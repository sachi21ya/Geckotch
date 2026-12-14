"""``nightplay bisect run``: bisect a chain with a fixed choice of oracle (ADR-0067, ADR-0068).

The oracle is chosen in one fixed order, the same for every chain:

1. explore: the base is explored (every run, as G7), then the tip, leaving out what the
   base showed in the same run; the first new failure, shrunk, is the repro.
2. Only when there is no repro, or the repro fails at the base too: the game's scenarios
   in the order of their file names; the first that fails twice at the tip and passes
   twice at the base. A time limit or the environment failing is "no failure".

Then both ends are checked and the chain halved three times; for the commit found, the
changed lines the oracle's play passed are counted.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from adapters.vcs_git import GitWorktrees
from apps.cli.bisect import LineReach, Oracle, Player, PlayError
from apps.cli.bisect_report import answer_text, write_report
from apps.cli.twin_quick import WithSettings
from core.bisect.search import Bisection, Stop, bisect
from core.i18n import Msg, t
from core.ports import WorkspacePort

TRIES = 2  # a scenario fails twice at the tip and passes twice at the base


@dataclass
class Run:
    """What a bisection did, for the report."""

    broken: str | None = None  # the explore could not run
    repro: bool = False
    explore: Bisection | None = None  # the bisection with the explore's repro
    tried: list[dict[str, object]] = field(default_factory=list)  # scenarios looked at
    oracle: Oracle | None = None  # the oracle the result is from
    result: Bisection | None = None
    reach: LineReach | None = None
    seconds: dict[int, float] = field(default_factory=dict)


def execute_bisect_run(chain_file: Path, *, player: Player, echo: Callable[[str], None]) -> int:
    chain = json.loads(chain_file.read_text(encoding="utf-8"))
    commits: list[str] = chain["commits"]
    order: list[str] = chain["order"]
    worktrees = GitWorktrees(Path(chain["clone"]), chain_file.parent / "worktrees")
    spaces: WorkspacePort = worktrees
    if chain.get("settings"):
        spaces = WithSettings(worktrees, Path(chain["settings"]), Path(chain["inside"]))
    tip = len(order)
    run = Run()

    def checkout(index: int) -> Path:
        folder = spaces.prepare(f"v{index}", commits[index]).path
        player.prepare(folder)
        return folder

    def halve(oracle: Oracle) -> Bisection:
        def reproduces(index: int) -> bool | None:
            started = time.monotonic()
            try:
                answer = player.reproduces(checkout(index), oracle)
            except PlayError as error:
                echo(str(error))
                answer = None
            run.seconds[index] = time.monotonic() - started
            name = order[index - 1] if index else t(Msg.BISECT_BASE)
            echo(t(Msg.BISECT_STEP, index=index, name=name, answer=answer_text(answer)))
            return answer

        return bisect(tip, reproduces)

    try:
        echo(t(Msg.BISECT_EXPLORE_BASE))
        known = player.known(checkout(0))
        echo(t(Msg.BISECT_EXPLORE, name=order[-1], known=len(known)))
        repro = player.explore(checkout(tip), known)
    except PlayError as error:
        run.broken = str(error)
        return write_report(chain_file, chain, run, echo)
    if repro is not None:
        run.repro = True
        run.oracle = Oracle("explore", repro=repro)
        run.explore = run.result = halve(run.oracle)
    if repro is None or (run.explore is not None and run.explore.stop is Stop.BASE_FAILS):
        run.oracle, run.result = None, None
        try:
            picked = _pick_scenario(player, checkout(tip), checkout(0), run, echo)
        except PlayError as error:
            echo(str(error))
            picked = None
        if picked is not None:
            run.oracle = picked
            run.result = halve(picked)
    if run.oracle is not None and run.result is not None and run.result.found is not None:
        found = run.result.found
        changes = worktrees.changes(commits[found - 1], commits[found])
        run.reach = player.lines(checkout(found), run.oracle, changes)
    return write_report(chain_file, chain, run, echo)


def _pick_scenario(
    player: Player, tip: Path, base: Path, run: Run, echo: Callable[[str], None]
) -> Oracle | None:
    for scenario in player.scenarios(tip):
        echo(t(Msg.BISECT_SCENARIO_TRY, scenario=scenario))
        failures = []
        for _ in range(TRIES):
            failure = player.verify(tip, scenario)
            if failure is None:
                break
            failures.append(failure)
        passed = 0
        if len(failures) == TRIES:
            for _ in range(TRIES):
                if player.verify(base, scenario) is not None:
                    break
                passed += 1
        run.tried.append({"scenario": scenario, "tip_failed": len(failures), "base_passed": passed})
        if passed == TRIES:
            return Oracle("scenario", scenario=scenario, signature=failures[0])
    return None
