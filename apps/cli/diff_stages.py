"""D in three stages for a PC that shares Godot under a measuring lock (ADR-0157).

One go holds the lock for the writer too, though the writer starts no Godot (in a trial its 89
writers used Read, Grep, Glob, Write and Edit only): in another, 80% of the held time was
the writer's.
``--stage`` with ``--place`` runs one stage as a command of its own:

- ``prepare``: the place, changed.md, the writer's tree and its one Godot import, the request
  and the manifest (Godot: run it under the lock);
- ``write``: the writer alone, on the prepared place (no Godot: run it outside the lock);
- ``judge``: the gate, the runs, the report and the removal of the copies (Godot: under it).

Each stage is the code one go runs, in the same order, so the report is one go's. The product
takes no lock here: the measuring side does, with its shared tools. Not with ``--twice``.

With ``--retry-on-gate-fail`` on Unity alone (ADR-0161 addendum 25; on Godot it is refused as
before), a ``judge`` whose gate did not pass the
first writer's tests makes the second writer's place, ``writer-2`` (its tree and import, as
``prepare`` does, with why the gate failed after its request on Unity), and ends with
WRITE_AGAIN: ``write`` and ``judge`` are then the second writer's, whose gate is the last."""

from __future__ import annotations

import shutil
from collections.abc import Callable
from dataclasses import replace
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING

from apps.cli.diff_judge import WRITERS, Change
from apps.cli.diff_runs import long_path
from apps.cli.gate_note import retry_note
from apps.cli.run import ExitCode
from apps.cli.unity_warm import warm_keep
from apps.cli.write import MANIFEST, REPORT, WriteOptions, prepare_write, run_writer
from core.i18n import Msg, t
from core.ports import ClockPort
from core.ports_host import ProcessSweepPort
from core.ports_loop import AgentPort, VersionPort

if TYPE_CHECKING:
    from apps.cli.diff_options import DiffOptions


class Stage(StrEnum):
    ALL = "all"
    PREPARE = "prepare"
    WRITE = "write"
    JUDGE = "judge"


NEXT = {"prepare": "write", "write": "judge"}
WRITE_AGAIN = 6  # DiffExit.WRITE_AGAIN: the gate failed and writer-2's place is made


def current_writer(place: Path) -> Path:
    """The writer whose turn it is: the second once its place is made (ADR-0161 addendum 25)."""
    second = place / WRITERS[1]
    return second if (second / MANIFEST).is_file() else place / WRITERS[0]


def refusal(options: DiffOptions) -> str | None:
    """Why these options cannot run, before anything is read; None when they can."""
    if options.stage == "all":
        return None
    if options.twice:
        return t(Msg.DIFF_STAGE_ALONE)
    if options.place is None:
        return t(Msg.DIFF_STAGE_NO_PLACE, stage=options.stage)
    return None


def not_ready(stage: str, place: Path) -> str | None:
    """Why ``stage`` cannot run on ``place`` yet (or any more); None when it can."""
    writer = current_writer(place)
    if stage == "prepare":
        used = place.exists() and any(place.iterdir())
        return t(Msg.DIFF_STAGE_PLACE_USED, place=str(place)) if used else None
    needs = {"write": (MANIFEST, "prepare"), "judge": (REPORT, "write")}[stage]
    if not (writer / needs[0]).is_file():
        return t(Msg.DIFF_STAGE_NOT_READY, stage=stage, place=str(place), before=needs[1])
    done = (writer / REPORT) if stage == "write" else (place / "report.json")
    if done.is_file():
        return t(Msg.DIFF_STAGE_DONE_ALREADY, stage=stage, place=str(place))
    return None


def run_stage(
    options: DiffOptions,
    change: Change,
    written: WriteOptions,
    *,
    changed_text: str,
    versions: VersionPort,
    agent_for: Callable[[Path, Path], AgentPort],
    sweeper: ProcessSweepPort,
    clock: ClockPort,
    echo: Callable[[str], None],
    gated: Callable[[Path, bool], int | None],
    base_failed: Callable[[Path], int | None],
) -> int:
    """One stage of one writer's D in ``change.place`` (``gated``: the gate, runs and report,
    given whether it is the last writer, or None when the gate failed and another may write;
    ``base_failed``: the report when the version before did not compile, or None)."""
    place, writer = change.place, written.out
    if options.stage == "prepare":
        place.mkdir(parents=True, exist_ok=True)
        (place / "changed.md").write_text(changed_text, "utf-8", newline="\n")
        game = prepare_write(written, versions=versions, echo=echo)
        if isinstance(game, int):  # Unity cannot compile the version before: said here, and
            said = base_failed(writer)  # the stages after say it again (ADR-0161 addendum 22)
            if said is not None:  # no stage after takes the copy away: it goes now
                shutil.rmtree(long_path(writer / "tree"), ignore_errors=True)
            return game if said is None else said
    elif options.stage == "write":
        echo(t(Msg.DIFF_WRITING, before=options.before, after=options.after,
               minutes=f"{options.minutes:g}"))  # fmt: skip
        game = writer / "tree" / change.inside
        code = run_writer(written, game, agent=agent_for(writer, change.top), sweeper=sweeper,
                          clock=clock, echo=echo)  # fmt: skip
        if code != ExitCode.OK:
            return code
    else:
        last = not options.retry_gate or writer.name != WRITERS[0]
        try:
            judged = gated(writer, last)
        finally:  # the copies of the repository, with its committed secrets (review C)
            warm_keep(versions, change.warm)  # Unity: the last Library for the next D
            for copy in (writer / "tree", place / "work"):
                shutil.rmtree(long_path(copy), ignore_errors=True)
        return judged if judged is not None else _write_again(written, change, versions, echo)
    echo(t(Msg.DIFF_STAGE_DONE, stage=options.stage, place=str(place),
           next=NEXT[options.stage]))  # fmt: skip
    return ExitCode.OK


def _write_again(
    first: WriteOptions, change: Change, versions: VersionPort, echo: Callable[[str], None]
) -> int:
    """The second writer's place, told why the first's gate failed (Unity): WRITE_AGAIN."""
    echo(t(Msg.DIFF_GATE_RETRY, path=str(first.out / "gate.json")))
    note = retry_note(first.out) if change.engine == "unity" else ""
    second = replace(first, out=change.place / WRITERS[1], note=note)
    game = prepare_write(second, versions=versions, echo=echo)
    if isinstance(game, int):
        return game
    echo(t(Msg.DIFF_STAGE_WRITE_AGAIN, place=str(second.out)))
    return WRITE_AGAIN
