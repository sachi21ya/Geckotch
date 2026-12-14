"""The one table of ``nightplay check``: value, criterion and verdict per line (ADR-0040)."""

from __future__ import annotations

from core.evaluation.check import (
    BUG_SHARE,
    FALSE_REPORT_LIMIT,
    MISS_RATIO_LIMIT,
    NOT_RUN_LIMIT,
    SECONDS_LIMIT,
    Check,
    Cores,
    Judged,
    Kind,
    Longest,
    Meta,
    Row,
)
from core.i18n import Msg, t

NOTHING = "-"


def render(check: Check, meta: Meta) -> str:
    lines = [t(Msg.CHECK_TITLE, label=meta.label), "", *_meta(check, meta), ""]
    lines += [t(Msg.CHECK_TABLE_HEAD), "|" + " --- |" * 4]
    lines += ["| " + " | ".join(cells) + " |" for cells in _table(check, meta.cores)]
    lines += ["", *_notes(check, meta)]
    return "\n".join(lines) + "\n"


def _meta(check: Check, meta: Meta) -> list[str]:
    cores = {
        Cores.P: Msg.CHECK_META_CORES_P,
        Cores.ALL: Msg.CHECK_META_CORES_ALL,
        None: Msg.CHECK_META_CORES_UNKNOWN,
    }[meta.cores]
    lines = [
        t(Msg.CHECK_META_CODE, commits=t(Msg.REPORT_LIST_SEP).join(meta.commits) or NOTHING),
        t(cores, source=meta.cores_source),
    ]
    if meta.plan_sha1:
        sha1 = t(Msg.REPORT_LIST_SEP).join(meta.plan_sha1)
        lines.append(t(Msg.CHECK_META_PLAN, sha1=sha1, started=meta.started))
    else:
        lines.append(t(Msg.CHECK_META_PLAN_MISSING))
    if meta.remeasured_label:
        count = len(check.remeasured)
        lines.append(t(Msg.CHECK_META_REMEASURED, label=meta.remeasured_label, count=count))
    return lines


def _table(check: Check, cores: Cores | None) -> list[tuple[str, str, str, str]]:
    return [
        _ran(check, Kind.BUGS, Msg.CHECK_ROW_RAN_BUGS),
        _ran(check, Kind.BENIGN, Msg.CHECK_ROW_RAN_BENIGN),
        (t(Msg.CHECK_ROW_FOUND), f"{check.found}/{check.total(Kind.BUGS)}", NOTHING, NOTHING),
        (t(Msg.CHECK_ROW_INTENDED), _named(check.intended), NOTHING, NOTHING),
        (t(Msg.CHECK_ROW_TUNING), _named(check.tuning), NOTHING, NOTHING),
        _miss_ratio(check),
        _false_alarms(check),
        _false_reports(check),
        _time(Msg.CHECK_ROW_BRANCH_TIME, check.longest_branch, cores),
        _time(Msg.CHECK_ROW_BASE_TIME, check.longest_base, cores),
    ]


def _ran(check: Check, kind: Kind, label: Msg) -> tuple[str, str, str, str]:
    total, ran = check.total(kind), check.ran(kind)
    share = check.not_run_share(kind)
    value = t(Msg.CHECK_RAN_VALUE, ran=ran, total=total, lost=total - ran, share=_percent(share))
    if any(row.kind is kind for row in check.remeasured):
        value += t(Msg.CHECK_RAN_AGAIN, ran=check.ran(kind, merged=True), total=total)
    value += t(Msg.CHECK_RAN_RETRIED, count=check.retried(kind))
    judged = Judged.FAIL if share > NOT_RUN_LIMIT else Judged.PASS
    limit = t(Msg.CHECK_RAN_LIMIT, limit=_percent(NOT_RUN_LIMIT))
    return (t(label), value, limit, _judged(judged))


def _miss_ratio(check: Check) -> tuple[str, str, str, str]:
    ratio = check.miss_ratio
    if ratio is None or check.baseline_misses is None:
        value = t(Msg.CHECK_MISS_RATIO_UNKNOWN, misses=check.misses)
    else:
        value = t(
            Msg.CHECK_MISS_RATIO_VALUE,
            misses=check.misses,
            baseline=check.baseline_misses,
            ratio=f"{ratio:.2f}",
        )
    limit = t(Msg.CHECK_AT_MOST, limit=MISS_RATIO_LIMIT)
    return (t(Msg.CHECK_ROW_MISS_RATIO), value, limit, _judged(check.miss_ratio_judged))


def _false_alarms(check: Check) -> tuple[str, str, str, str]:
    alarms = check.false_alarms
    value = f"{len(alarms)}/{check.ran(Kind.BENIGN, merged=True)}"
    if alarms:
        value = t(Msg.REPORT_ASIDE, text=value, aside=_names(alarms))
    return (t(Msg.CHECK_ROW_FALSE_ALARMS), value, NOTHING, NOTHING)


def _false_reports(check: Check) -> tuple[str, str, str, str]:
    share = check.false_report_share
    value = NOTHING if share is None else f"{_percent(share)}%"
    label = t(Msg.CHECK_ROW_FALSE_REPORTS, bugs=_percent(BUG_SHARE))
    limit = t(Msg.CHECK_AT_MOST, limit=f"{_percent(FALSE_REPORT_LIMIT)}%")
    return (label, value, limit, _judged(check.false_report_judged))


def _time(label: Msg, longest: Longest | None, cores: Cores | None) -> tuple[str, str, str, str]:
    limit = t(Msg.CHECK_TIME_LIMIT, seconds=round(SECONDS_LIMIT))
    if longest is None:
        return (t(label), NOTHING, limit, NOTHING)
    value = t(
        Msg.CHECK_TIME_VALUE,
        seconds=round(longest.seconds),
        game=longest.game,
        name=longest.name,
    )
    if cores is not Cores.P:
        judged = Judged.REFERENCE
    else:
        judged = Judged.PASS if longest.seconds <= SECONDS_LIMIT else Judged.FAIL
    return (t(label), value, limit, _judged(judged))


def _notes(check: Check, meta: Meta) -> list[str]:
    lines = []
    if check.baseline_misses is not None:
        lines.append(
            t(
                Msg.CHECK_NOTE_BASELINE,
                misses=check.baseline_misses,
                total=check.total(Kind.BUGS),
                source=meta.baseline_source,
            )
        )
    elif check.baseline_unknown:
        names = t(Msg.REPORT_LIST_SEP).join(check.baseline_unknown)
        lines.append(t(Msg.CHECK_NOTE_BASELINE_UNKNOWN, source=meta.baseline_source, names=names))
    else:
        lines.append(t(Msg.CHECK_NOTE_NO_BASELINE))
    lost = [row for row in check.first if not row.ran]
    if not lost:
        lines.append(t(Msg.CHECK_NOT_RUN_NONE))
    else:
        lines.append(t(Msg.CHECK_NOT_RUN_HEAD, count=len(lost)))
        lines += [f"  {line}" for line in _groups(lost)]
    if check.base_gaps:
        gaps = t(Msg.REPORT_LIST_SEP).join(
            t(
                Msg.CHECK_BASE_GAP,
                game=gap.game,
                kind=gap.kind.value,
                count=len(gap.runs),
                runs=t(Msg.REPORT_LIST_SEP).join(gap.runs),
            )
            for gap in check.base_gaps
        )
        lines.append(t(Msg.CHECK_BASE_GAPS, sets=gaps))
    return lines


def _groups(lost: list[Row]) -> list[str]:
    """The branches that did not run, one line per set and reason."""
    groups: dict[tuple[str, Kind, str], list[Row]] = {}
    for row in lost:
        groups.setdefault((row.game, row.kind, row.reason), []).append(row)
    return [
        t(
            Msg.CHECK_NOT_RUN_GROUP,
            game=game,
            kind=kind.value,
            count=len(rows),
            names=_names(rows),
            reason=reason,
        )
        for (game, kind, reason), rows in groups.items()
    ]


def _named(rows: tuple[Row, ...]) -> str:
    if not rows:
        return t(Msg.CHECK_COUNT, count=0)
    return t(Msg.CHECK_COUNT_NAMES, count=len(rows), names=_names(rows))


def _names(rows: tuple[Row, ...] | list[Row]) -> str:
    return t(Msg.REPORT_LIST_SEP).join(row.branch for row in rows)


def _judged(judged: Judged) -> str:
    return {
        Judged.PASS: t(Msg.CHECK_PASS),
        Judged.FAIL: t(Msg.CHECK_FAIL),
        Judged.REFERENCE: t(Msg.CHECK_REFERENCE),
        Judged.NONE: NOTHING,
    }[judged]


def _percent(share: float) -> int:
    return round(share * 100)
