"""The steps of ``nightplay twin`` after a branch's first judgement that run its runs again: the
confirm, once (ADR-0028), and the reruns, N times, counted per value (ADR-0119). Moved out of
twin.py as they were (PM np-pm-3 12/01: twin.py had passed 400 lines); nothing they do changed.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path

from apps.cli.godot_project import GodotProject
from apps.cli.twin_steps import Pass, PassContext, observe
from core.i18n import Msg, t
from core.ports import ClockPort
from core.twin import BranchTwin, Unit, confirm, judge, runs_to_confirm
from core.twin.compare import NoiseMask
from core.twin.rerun import rerun_counted

_SHOWN_TESTS = 5


@dataclass(frozen=True)
class BranchView:
    """One branch's checkout as the steps that run its runs again see it."""

    branch: str
    commit: str
    own: PassContext
    project: GodotProject
    path: Path
    reference: Mapping[str, Unit]
    mask: NoiseMask
    texts: Sequence[tuple[str, str]]
    changed: frozenset[str]


def judge_again(view: BranchView, runs: frozenset[str]) -> tuple[BranchTwin, Pass]:
    """The same checkout, those runs only, judged with every test counted."""
    once_more = observe(replace(view.own, only=runs, checkpoints=False), view.project, view.path)
    again = judge(
        view.branch,
        view.commit,
        {run: unit for run, unit in view.reference.items() if run in runs},
        once_more.units,
        view.mask,
        texts=view.texts,
        every_test=True,
        changed=view.changed,
    )
    return again, once_more


def confirmed(
    row: BranchTwin,
    view: BranchView,
    watched: Mapping[str, str],
    shown: Sequence[str],
    *,
    on: bool,
    clock: ClockPort,
) -> BranchTwin:
    """``row`` with what does not show again taken out, and a note of it (ADR-0028)."""
    asked = runs_to_confirm(row, watched=shown) if on else frozenset()
    if not asked:
        return row
    # The same checkout, the same runs: what the code makes shows again.
    t_again = clock.monotonic()
    again, once_more = judge_again(view, asked)
    row = _seen_again(confirm(row, again, asked), watched, asked, once_more)
    if row.unrepeated:
        note = t(
            Msg.TWIN_NOTE_UNREPEATED,
            asked=len(asked),
            seconds=round(clock.monotonic() - t_again),
            count=len(row.unrepeated),
            runs=", ".join(row.unrepeated[:_SHOWN_TESTS]),
        )
        row = replace(row, notes=(*row.notes, note))
    return row


def counted(row: BranchTwin, view: BranchView, reruns: int) -> BranchTwin:
    """How many of N reruns show each value again: told, nothing dropped (ADR-0119)."""
    return rerun_counted(row, reruns, lambda runs: judge_again(view, runs)[0])


def _seen_again(
    row: BranchTwin, watched: Mapping[str, str], asked: frozenset[str], again: Pass
) -> BranchTwin:
    """``row`` without the watchers' findings that the same run, run again, did not show.

    A run that was not run again proves nothing either way: its finding stays.
    """
    gone = {run for run in watched if run in asked and run in again.units} - set(again.watchers)
    if not gone:
        return row
    return replace(
        row,
        watchers=tuple(text for run, text in watched.items() if run not in gone),
        unrepeated=tuple(sorted({*row.unrepeated, *gone})),
    )
