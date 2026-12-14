"""The replay's reach in the report: functions (ADR-0056) and lines (ADR-0057)."""

from __future__ import annotations

from collections import Counter
from pathlib import PurePosixPath

from core.i18n import Msg, t
from core.twin.hits import ReplayReach, Unknown
from core.twin.lines import LineHits

_SHOWN_RUNS = 5


def hits_line(branch: str, hits: ReplayReach) -> str:
    """Which changed functions a replay of the branch's play passed (ADR-0056)."""
    ordered = sorted(hits.functions, key=lambda f: (f.unknown is not None, -f.runs, f.path, f.name))
    shown = [
        t(Msg.TWIN_HITS_ITEM, name=f.name, file=_file(f.path), runs=f.runs, same=hits.same)
        if f.unknown is None
        else t(Msg.TWIN_HITS_UNKNOWN, name=f.name, file=_file(f.path), why=_why(f.unknown))
        for f in ordered[:_SHOWN_RUNS]
    ]
    if len(ordered) > _SHOWN_RUNS:
        shown.append(t(Msg.TWIN_HITS_MORE, count=len(ordered) - _SHOWN_RUNS))
    return t(
        Msg.TWIN_NOTE_HITS,
        branch=branch,
        total=len(hits.functions),
        passed=hits.passed,
        functions=t(Msg.REPORT_LIST_SEP).join(shown) or "-",
        same=hits.same,
        planned=hits.planned,
        differed=hits.differed,
        lost=hits.lost,
        outside=hits.outside,
        other=hits.other_files,
    ) + (_lines_text(hits.lines) if hits.lines else "")


def _lines_text(lines: tuple[LineHits, ...]) -> str:
    """How many changed lines a replay passed (ADR-0057)."""
    whys = Counter(line.unknown for line in lines if line.unknown is not None)
    shown = "".join(
        t(Msg.REPORT_LINES_WHY, why=t(Msg(f"twin.message.lines_why_{why.value}")), count=count)
        for why, count in whys.items()
    )
    return t(
        Msg.TWIN_HITS_LINES,
        total=len(lines),
        passed=sum(1 for line in lines if line.runs > 0),
        deleted=sum(1 for line in lines if line.deleted),
        unknown=sum(whys.values()),
        whys=shown,
    )


def _why(unknown: Unknown) -> str:
    return t(Msg(f"twin.message.hits_why_{unknown.value}"))


def _file(path: str) -> str:
    return PurePosixPath(path).name


def hits_json(hits: ReplayReach | None) -> dict[str, object] | None:
    if hits is None:
        return None
    return {
        "planned": hits.planned,
        "same": hits.same,
        "differed": hits.differed,
        "lost": hits.lost,
        "outside": hits.outside,
        "other_files": hits.other_files,
        "functions": [
            {
                "path": f.path,
                "name": f.name,
                "runs": f.runs,
                "unknown": f.unknown.value if f.unknown is not None else None,
            }
            for f in hits.functions
        ],
        "lines": [
            {
                "path": line.path,
                "function": line.function,
                "runs": line.runs,
                "deleted": line.deleted,
                "unknown": line.unknown.value if line.unknown is not None else None,
            }
            for line in hits.lines
        ],
    }
