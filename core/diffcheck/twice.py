"""D written twice (ADR-0147): the one place where the tries' verdicts become one.

Two writers write tests apart and each try runs as D runs once. From the records, telling a
change when either try told one (OR) took the bugs found on 100 sets from 74% to 80%, and the
harmless sets told stayed at 20%. So a try that said "changed" makes it "changed". Without one,
a try that compared to the end and found nothing says "same"; otherwise the most telling of the
other answers is kept, in ORDER. A try that ended without a report is left out.
Each try's writer, gate and judge are D's own, unchanged.
"""

from __future__ import annotations

from collections.abc import Sequence

from core.diffcheck.model import Verdict

ORDER: tuple[Verdict, ...] = (
    "changed",
    "same",
    "undecided",
    "base_did_not_run",
    "gate_failed",
    "no_tests",
)


def combine(verdicts: Sequence[Verdict | None]) -> tuple[Verdict, list[int]]:
    """The tries' one verdict, and the tries (counted from 1) that told a change. A try that
    ended without a report (None: git, Godot, the ref) says nothing."""
    answered = [one for one in verdicts if one is not None]
    if not answered:
        raise ValueError("no try to combine")
    told = [number for number, one in enumerate(verdicts, start=1) if one == "changed"]
    return min(answered, key=ORDER.index), told
