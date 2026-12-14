"""A strong difference counts when the same run shows it again (ADR-0028).

The frame gate makes a game repeat itself, so a branch is run once. Not everything is
gated: a test of the game that waits on the wall clock, a node freed when a sound ends.
The base's three passes find what does not repeat there, and those runs are left out.
That does not catch a run that happens to differ in the branch's single pass, once in
hundreds of runs: it would be a find by chance, in a bug's branch and in a harmless
one alike.

So the runs behind a branch's verdict are run once more: those that differ strongly,
and in a change of the code those where amounts took another course (ADR-0031). A
finding stays when its run differs that way again on at least one of the same keys. A
real difference is made by the code and shows every time; one made by the clock rarely
shows twice.

The same holds for what a watcher finds (an error, a crash, a game that does not
answer): the run is run once more, and the finding counts when a watcher finds
something in it again (ADR-0038). Dropping it is the caller's part: the watchers'
findings come with the pass, not with the comparison.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import replace

from core.twin.report import BranchTwin, RunFinding

MAX_CONFIRM = 6  # runs run again per branch; a branch that differs in more is no chance


def runs_to_confirm(
    row: BranchTwin, limit: int = MAX_CONFIRM, watched: Iterable[str] = ()
) -> frozenset[str]:
    """The runs the verdict rests on, up to ``limit``: strongest first, then ``watched``.

    ``watched``: the runs a watcher found something in.
    """
    moved = {finding.run for finding in row.moved}
    runs: list[str] = []
    for finding in row.findings:
        if (finding.shape.strong or finding.run in moved) and finding.run not in runs:
            runs.append(finding.run)
    runs += [run for run in watched if run not in runs]
    return frozenset(runs[:limit])


def confirm(row: BranchTwin, again: BranchTwin, asked: frozenset[str]) -> BranchTwin:
    """``row`` without the strong findings that ``again`` (the same runs, once more) lacks.

    ``again`` is judged with every test counted, so each run stands for itself. A run
    that could not be run again proves nothing either way: its finding stays.
    """
    second = {finding.run: finding for finding in again.findings}
    untold = set(again.unpaired)

    def chance(finding: RunFinding) -> bool:
        keys = {*finding.strong_keys, *finding.moving_keys}
        if not keys or finding.run not in asked or finding.run in untold:
            return False
        other = second.get(finding.run)
        return other is None or not keys & {*other.strong_keys, *other.moving_keys}

    dropped = {f.run for f in row.findings if chance(f)}
    if not dropped:
        return row
    return replace(
        row,
        findings=tuple(f for f in row.findings if f.run not in dropped),
        unrepeated=tuple(sorted(dropped)),
    )
