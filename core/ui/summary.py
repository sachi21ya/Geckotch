"""Each warning in one line (ADR-0119; PM np-pm-3 12/01): which test, how many values changed,
one of them before and after in the new version, and, when the check ran them again, in how
many of the reruns it showed. The value shown is the one seen most, then the shortest.

Pure: a Check in, lines out. Values are cut to CUT characters and stay text (the page shows
them as text only, as it does the table).
"""

from __future__ import annotations

from dataclasses import dataclass

from core.i18n import Msg, t
from core.ui.checks import Check, ValueRow

CUT = 40


@dataclass(frozen=True)
class Summary:
    branch: str
    run: str
    changed: int  # the values the list counts in this warning
    key: str  # the shown value's name, its last two parts
    before: str
    after: str
    head: str  # the new version's short commit
    seen: int | None  # None: the check did not run it again
    reruns: int


def summaries(check: Check) -> tuple[Summary, ...]:
    groups: dict[tuple[str, str], list[ValueRow]] = {}
    for value in check.values:
        if value.counted:
            groups.setdefault((value.branch, value.run), []).append(value)
    out = []
    for (branch, run), rows in groups.items():
        shown = min(rows, key=lambda v: (-(v.seen or 0), len(v.before) + len(v.after)))
        out.append(Summary(
            branch=branch, run=run, changed=len(rows), key="/".join(shown.key.split("/")[-2:]),
            before=_cut(t(Msg.UI_MISSING) if shown.before_missing else shown.before),
            after=_cut(t(Msg.UI_MISSING) if shown.after_missing else shown.after),
            head=check.head, seen=shown.seen, reruns=shown.reruns,
        ))  # fmt: skip
    return tuple(out)


def summary_text(summary: Summary) -> str:
    line = t(Msg.UI_SUMMARY_LINE, run=summary.run, count=summary.changed, key=summary.key,
             before=summary.before, after=summary.after, head=summary.head)  # fmt: skip
    if summary.seen is None or not summary.reruns:
        return line
    return line + t(Msg.UI_SUMMARY_RERUNS, seen=summary.seen, reruns=summary.reruns)


def _cut(text: str) -> str:
    return text if len(text) <= CUT else text[:CUT] + "…"
