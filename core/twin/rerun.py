"""How many of N reruns show a warning's values again (ADR-0119; bet F, PM np-pm-3 12/01).

Bet F found that the triage's survivors, real or false, all show again when run again (G3 and
realdev: 22/22 and 4/4). So a rerun does not sort them; it tells the person a warning is not
chance. The runs behind a suspect branch's open findings (the strongest first, as many as the
confirm, ADR-0028) are run N times more on the same checkout, each judged with every test
counted, and each value of a finding counts the reruns in which its key differs strongly again.
Nothing is dropped and the verdict stays: a warning shown once is shown with 0/N.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import replace

from core.twin.confirm import MAX_CONFIRM
from core.twin.report import BranchTwin, Verdict


def rerun_runs(row: BranchTwin, limit: int = MAX_CONFIRM) -> frozenset[str]:
    """The runs to run again: those of a suspect branch's open findings, strongest first."""
    if row.verdict is not Verdict.SUSPECT:
        return frozenset()
    return frozenset([finding.run for finding in row.findings if finding.open_keys][:limit])


def count_seen(row: BranchTwin, again: Sequence[BranchTwin]) -> BranchTwin:
    """``row`` with each finding's values counted over the reruns ``again``; as it was if none."""
    if not again:
        return row
    shown = [
        {finding.run: set(finding.strong_keys) for finding in rerun.findings} for rerun in again
    ]
    findings = tuple(
        replace(
            finding,
            seen=tuple(
                (item.key, sum(item.key in keys.get(finding.run, set()) for keys in shown))
                for item in finding.evidence
            ),
        )
        for finding in row.findings
    )
    return replace(row, findings=findings, reruns=len(again))


def rerun_counted(
    row: BranchTwin, times: int, run_again: Callable[[frozenset[str]], BranchTwin]
) -> BranchTwin:
    """``row`` counted over ``times`` reruns of its runs (``run_again``: the same checkout, those
    runs only, judged with every test counted); as it was with 0 times or nothing to rerun."""
    runs = rerun_runs(row) if times > 0 else frozenset()
    return count_seen(row, [run_again(runs) for _ in range(times)]) if runs else row
