"""Compare an evaluation run with the previous one and write its table (G7, ADR-0020)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from core.evaluation.model import Alarm, BranchResult, Detection, EvalResult, Method
from core.i18n import Msg, t
from core.scenario import Watcher

SHORT_COMMIT = 7


class ChangeKind(StrEnum):
    REGRESSED = "regressed"  # found before, not now
    WEAKER = "weaker"  # still found, but one of the methods lost it
    IMPROVED = "improved"
    STRONGER = "stronger"
    NEW_ALARM = "new_alarm"  # main shows something it did not before
    ALARM_GONE = "alarm_gone"
    SETTINGS = "settings"  # the runs differ in how they were measured

    @property
    def is_regression(self) -> bool:
        return self in (ChangeKind.REGRESSED, ChangeKind.WEAKER, ChangeKind.NEW_ALARM)


@dataclass(frozen=True)
class Change:
    kind: ChangeKind
    branch: str
    detail: str  # for people


def compare(previous: EvalResult | None, current: EvalResult) -> list[Change]:
    """What got worse or better since the previous run. Branches only one run has
    measured are not compared."""
    if previous is None:
        return []
    changes: list[Change] = []
    if (previous.runs, previous.seed) != (current.runs, current.seed):
        detail = f"explore {previous.runs} → {current.runs}, seed {previous.seed} → {current.seed}"
        changes.append(Change(ChangeKind.SETTINGS, current.base.branch, detail))
    before = {row.branch: row for row in previous.branches}
    for row in current.branches:
        old = before.get(row.branch)
        if old is None:
            continue
        lost = sorted(old.methods() - row.methods())
        gained = sorted(row.methods() - old.methods())
        if old.found and not row.found:
            changes.append(Change(ChangeKind.REGRESSED, row.branch, _how(old)))
        elif lost and row.found:
            changes.append(Change(ChangeKind.WEAKER, row.branch, ", ".join(lost)))
        if row.found and not old.found:
            changes.append(Change(ChangeKind.IMPROVED, row.branch, _how(row)))
        elif gained and old.found:
            changes.append(Change(ChangeKind.STRONGER, row.branch, ", ".join(gained)))
    old_alarms = {alarm.key(): alarm for alarm in previous.base.alarms}
    new_alarms = {alarm.key(): alarm for alarm in current.base.alarms}
    for key, alarm in new_alarms.items():
        if key not in old_alarms:
            changes.append(Change(ChangeKind.NEW_ALARM, current.base.branch, _alarm(alarm)))
    for key, alarm in old_alarms.items():
        if key not in new_alarms:
            changes.append(Change(ChangeKind.ALARM_GONE, current.base.branch, _alarm(alarm)))
    return changes


def render(result: EvalResult, previous_name: str | None, changes: list[Change]) -> str:
    found = sum(row.found for row in result.branches)
    regressed = {c.branch for c in changes if c.kind in (ChangeKind.REGRESSED, ChangeKind.WEAKER)}
    lines = [
        t(Msg.EVAL_TITLE, stamp=result.stamp),
        "",
        t(Msg.EVAL_META_NIGHTPLAY, commit=_short(result.nightplay_commit)),
        t(Msg.EVAL_META_BASE, branch=result.base.branch, commit=_short(result.base.commit)),
        t(Msg.EVAL_META_EXPLORE, runs=result.runs, seed=result.seed),
    ]
    if previous_name is not None:
        lines.append(t(Msg.EVAL_META_PREVIOUS, name=previous_name))
    lines += ["", t(Msg.EVAL_CHANGES_HEAD), ""]
    if previous_name is None:
        lines.append(t(Msg.EVAL_NO_PREVIOUS))
    elif not changes:
        lines.append(t(Msg.EVAL_NO_CHANGE))
    lines += [f"- {describe_change(change)}" for change in changes]
    lines += ["", t(Msg.EVAL_RESULTS_HEAD), "", t(Msg.EVAL_TABLE_HEAD), "|" + " --- |" * 8]
    lines.append(_base_row(result))
    lines += [_row(row, row.branch in regressed) for row in result.branches]
    lines += [
        "",
        t(
            Msg.EVAL_SUMMARY,
            total=len(result.branches),
            found=found,
            alarms=len(result.base.alarms),
        ),
    ]
    notes = _notes(result)
    if notes:
        lines += ["", t(Msg.EVAL_NOTES_HEAD), ""] + [f"- {note}" for note in notes]
    return "\n".join(lines) + "\n"


def describe_change(change: Change) -> str:
    keys = {
        ChangeKind.REGRESSED: Msg.EVAL_CHANGE_REGRESSED,
        ChangeKind.WEAKER: Msg.EVAL_CHANGE_WEAKER,
        ChangeKind.IMPROVED: Msg.EVAL_CHANGE_IMPROVED,
        ChangeKind.STRONGER: Msg.EVAL_CHANGE_STRONGER,
        ChangeKind.NEW_ALARM: Msg.EVAL_CHANGE_NEW_ALARM,
        ChangeKind.ALARM_GONE: Msg.EVAL_CHANGE_ALARM_GONE,
        ChangeKind.SETTINGS: Msg.EVAL_CHANGE_SETTINGS,
    }
    return t(keys[change.kind], branch=change.branch, detail=change.detail)


def watcher_label(watcher: str) -> str:
    try:
        return Watcher(watcher).label
    except ValueError:
        return t(Msg.EVAL_EXPECTATION)


def _base_row(result: EvalResult) -> str:
    base = result.base
    alarms = t(Msg.EVAL_ALARM_COUNT, count=len(base.alarms)) if base.alarms else _none()
    cells = [
        t(Msg.EVAL_BASE_NAME, branch=base.branch),
        "-",
        "-",
        "-",
        "-",
        _seconds(base.duration_s),
        alarms,
        _short(base.commit),
    ]
    return _cells(cells)


def _row(row: BranchResult, regressed: bool) -> str:
    name = t(Msg.EVAL_REGRESSED_NAME, branch=row.branch) if regressed else row.branch
    if not row.found:
        cells = [name, t(Msg.EVAL_FOUND_NO), "-", "-", "-"]
    else:
        watchers = dict.fromkeys(watcher_label(d.watcher) for d in row.detections)
        cells = [
            name,
            t(Msg.EVAL_FOUND_YES),
            t(Msg.REPORT_LIST_SEP).join(watchers),
            "<br>".join(_method(d) for d in row.detections),
            _length(row.detections),
        ]
    same = max((d.on_main for d in row.detections), default=0)
    alarm = t(Msg.EVAL_ALARM_SAME, count=same) if same else _none()
    cells += [_seconds(row.duration_s), alarm, _short(row.commit)]
    return _cells(cells)


def _method(detection: Detection) -> str:
    if detection.method is Method.VERIFY:
        return t(Msg.EVAL_METHOD_VERIFY, scenario=detection.scenario or "-")
    if detection.method is Method.SETUP:
        return t(Msg.EVAL_METHOD_SETUP, name=detection.scenario or "-")
    return t(Msg.EVAL_METHOD_EXPLORE, trial=detection.trial, runs=detection.runs)


def _length(detections: list[Detection]) -> str:
    for detection in detections:
        if detection.moves_before is not None and detection.moves_after is not None:
            return t(
                Msg.EVAL_LENGTH_MOVES, before=detection.moves_before, after=detection.moves_after
            )
    for detection in detections:
        if detection.moves_before is not None:  # a set that does not shrink (R0)
            return t(Msg.EVAL_LENGTH_NOT_SHRUNK, before=detection.moves_before)
    return t(Msg.EVAL_LENGTH_SCENARIO)


def _notes(result: EvalResult) -> list[str]:
    notes = [_alarm_note(alarm, result.runs) for alarm in result.base.alarms]
    notes += [t(Msg.REPORT_LABELLED, label=result.base.branch, text=n) for n in result.base.notes]
    for row in result.branches:
        notes += [t(Msg.REPORT_LABELLED, label=row.branch, text=note) for note in row.notes]
        notes += [
            t(Msg.EVAL_NOTE_REPRO, branch=row.branch, path=d.repro)
            for d in row.detections
            if d.repro
        ]
    return notes


def _alarm_note(alarm: Alarm, runs: int) -> str:
    if alarm.method is Method.VERIFY:
        return t(
            Msg.EVAL_MAIN_ALARM_VERIFY,
            scenario=alarm.scenario,
            watcher=watcher_label(alarm.watcher),
            name=alarm.name,
        )
    return t(
        Msg.EVAL_MAIN_ALARM_EXPLORE,
        watcher=watcher_label(alarm.watcher),
        name=alarm.name,
        scene=alarm.scene or "-",
        count=len(alarm.trials),
        runs=runs,
        trials=", ".join(str(i + 1) for i in alarm.trials[:10]),
    )


def _how(row: BranchResult) -> str:
    return t(Msg.REPORT_LIST_SEP).join(
        f"{d.method.value} {watcher_label(d.watcher)} {d.name}" for d in row.detections
    )


def _alarm(alarm: Alarm) -> str:
    where = alarm.scenario if alarm.method is Method.VERIFY else alarm.scene
    said = f"{alarm.method.value} {watcher_label(alarm.watcher)} {alarm.name}"
    return t(Msg.REPORT_ASIDE, text=said, aside=where or "-")


def _cells(cells: list[str]) -> str:
    return "| " + " | ".join(cell.replace("|", "/") for cell in cells) + " |"


def _short(commit: str | None) -> str:
    return commit[:SHORT_COMMIT] if commit else "-"


def _seconds(seconds: float) -> str:
    return t(Msg.EVAL_SECONDS, seconds=round(seconds))


def _none() -> str:
    return t(Msg.EVAL_ALARM_NONE)
