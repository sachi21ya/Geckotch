"""The table of a twin evaluation, and its JSON copy (ADR-0022, ADR-0025)."""

from __future__ import annotations

import json

from core.i18n import Msg, t
from core.twin.compare import MISSING, Value
from core.twin.coverage import keys_json, keys_line
from core.twin.grade import Shape
from core.twin.hits_table import hits_json, hits_line
from core.twin.reach import Reach
from core.twin.report import BranchTwin, RunFinding, TwinResult, Verdict

RESULT_SCHEMA = "nightplay/twin-result@1"
SHORT_COMMIT = 7
_SHOWN_VALUE = 60  # characters of a value in the table
_SHOWN_RUNS = 5
_SHOWN_SCENES = 8
_SHOWN_FINDING = 160  # characters of what a watcher saw


def shape_label(shape: Shape) -> str:
    return {
        Shape.NONE: "-",
        Shape.DRIFT: t(Msg.TWIN_SHAPE_DRIFT),
        Shape.STALLED: t(Msg.TWIN_SHAPE_STALLED),
        Shape.OUTCOME: t(Msg.TWIN_SHAPE_OUTCOME),
    }[shape]


def verdict_label(verdict: Verdict, *, geckotch: bool = False) -> str:
    """``geckotch``: the words of the Geckotch check, which lists what changed and may
    not say it found a bug (G3, PM 2026-11-25); ``nightplay twin`` keeps its own."""
    suspect = Msg.GECKOTCH_VERDICT_CHANGED if geckotch else Msg.TWIN_VERDICT_SUSPECT
    return {
        Verdict.NONE: "-",
        Verdict.INTENDED: t(Msg.TWIN_VERDICT_INTENDED),
        Verdict.SUSPECT: t(suspect),
        Verdict.TUNING: t(Msg.TWIN_VERDICT_TUNING),
    }[verdict]


def change_label(kind: str) -> str:
    labels = {
        "silent": Msg.TWIN_CHANGE_SILENT,
        "revalue": Msg.TWIN_CHANGE_REVALUE,
        "structural": Msg.TWIN_CHANGE_STRUCTURAL,
    }
    return t(labels[kind]) if kind in labels else "-"


def describe_finding(finding: RunFinding) -> str:
    """The run, the frame, and the strongest key with its two values."""
    if not finding.evidence:
        return finding.run
    first = finding.evidence[0]
    return t(
        Msg.TWIN_FIRST,
        run=finding.run,
        frame=first.frame,
        key=first.key,
        base=_shown(first.base),
        other=_shown(first.other),
    )


def render_result(result: TwinResult, *, geckotch: bool = False) -> str:
    found = sum(row.found for row in result.branches)
    lines = [
        t(Msg.TWIN_TITLE, stamp=result.stamp),
        "",
        t(Msg.EVAL_META_NIGHTPLAY, commit=result.nightplay_commit[:SHORT_COMMIT]),
        t(Msg.TWIN_META_BASE, branch=result.base, commit=result.base_commit[:SHORT_COMMIT]),
        t(Msg.TWIN_META_RUNS, runs=result.runs),
    ]
    if result.self_check is not None:
        check = result.self_check
        lines.append(
            t(Msg.TWIN_SELF_CHECK, strong=check.strong, weak=len(check.findings) - check.strong)
        )
    if result.unsteady:
        shown = ", ".join(result.unsteady[:_SHOWN_RUNS])
        lines.append(t(Msg.TWIN_UNSTEADY, count=len(result.unsteady), runs=shown))
    noise = ", ".join(sorted(result.noise.keys)) or "-"
    lines.append(t(Msg.TWIN_NOISE, keys=noise))
    if result.keys is not None:
        lines.append(keys_line(result.keys))
    if result.reach is not None:
        lines += reach_lines(result.reach)
    lines += [
        "",
        t(Msg.EVAL_RESULTS_HEAD),
        "",
        t(Msg.TWIN_TABLE_HEAD),
        "|" + " --- |" * 11,
    ]
    lines += [_row(row, geckotch=geckotch) for row in result.branches]
    unasserted = sum(row.found_unasserted for row in result.branches)
    lines += [
        "",
        t(Msg.TWIN_SUMMARY, total=len(result.branches), found=found),
        t(Msg.TWIN_SUMMARY_UNASSERTED, found=unasserted),
        t(
            Msg.TWIN_SUMMARY_NO_TESTS,
            found=sum(row.found_unasserted or row.found_by_watcher for row in result.branches),
        ),
        t(
            Msg.GECKOTCH_SUMMARY_VERDICT if geckotch else Msg.TWIN_SUMMARY_VERDICT,
            total=len(result.branches),
            suspect=sum(row.verdict is Verdict.SUSPECT for row in result.branches),
            no_tests=sum(row.suspect_without_tests for row in result.branches),
            intended=sum(row.verdict is Verdict.INTENDED for row in result.branches),
            tuning=sum(row.verdict is Verdict.TUNING for row in result.branches),
        ),
    ]
    notes = list(result.notes)
    rows = [*result.branches, *([result.self_check] if result.self_check else [])]
    for row in rows:
        notes += [t(Msg.REPORT_LABELLED, label=row.branch, text=note) for note in row.notes]
        notes += [t(Msg.TWIN_NOTE_GENERIC, branch=row.branch, detail=w) for w in row.watchers]
        notes += _explained(row)
        if row.hits is not None and (row.hits.functions or row.hits.outside or row.hits.lines):
            notes.append(hits_line(row.branch, row.hits))
        if row.verdict is Verdict.TUNING:
            values = ", ".join(row.tuned[:_SHOWN_RUNS])
            tuned = Msg.GECKOTCH_NOTE_TUNED if geckotch else Msg.TWIN_NOTE_TUNED
            notes.append(t(tuned, branch=row.branch, values=values))
        if row.later:
            notes.append(t(Msg.TWIN_NOTE_LATER, branch=row.branch, count=row.later))
        if row.unpaired:
            shown = ", ".join(row.unpaired[:_SHOWN_RUNS])
            notes.append(
                t(Msg.TWIN_NOTE_UNPAIRED, branch=row.branch, count=len(row.unpaired), runs=shown)
            )
        for finding in row.findings[1:_SHOWN_RUNS]:
            notes.append(
                t(
                    Msg.TWIN_NOTE_ALSO,
                    branch=row.branch,
                    shape=shape_label(finding.shape),
                    detail=describe_finding(finding),
                )
            )
    if notes:
        lines += ["", t(Msg.EVAL_NOTES_HEAD), ""] + [f"- {note}" for note in notes]
    return "\n".join(lines) + "\n"


def _explained(row: BranchTwin) -> list[str]:
    """What was explained of a branch's strong differences, and what was left open."""
    echoed = sum(finding.echoed for finding in row.findings)
    controlled = sum(finding.controlled for finding in row.findings)
    still = [finding for finding in row.findings if finding.open_keys]
    notes: list[str] = []
    if echoed or controlled:
        notes.append(
            t(
                Msg.TWIN_NOTE_EXPLAINED,
                branch=row.branch,
                echoed=echoed,
                controlled=controlled,
                open=len(still),
            )
        )
    if still and (echoed or controlled or row.change == "revalue"):
        keys = ", ".join(still[0].open_keys[:_SHOWN_RUNS])
        notes.append(t(Msg.TWIN_NOTE_OPEN, branch=row.branch, run=still[0].run, keys=keys))
    return notes


def _row(row: BranchTwin, *, geckotch: bool = False) -> str:
    first = describe_finding(row.findings[0]) if row.findings else "-"
    cells = [
        row.branch,
        verdict_label(row.verdict, geckotch=geckotch),
        change_label(row.change),
        t(Msg.EVAL_FOUND_YES) if row.found else t(Msg.EVAL_FOUND_NO),
        t(Msg.EVAL_FOUND_YES) if row.found_unasserted else t(Msg.EVAL_FOUND_NO),
        t(Msg.EVAL_FOUND_YES) if row.found_by_watcher else t(Msg.EVAL_FOUND_NO),
        shape_label(row.shape),
        f"{len(row.findings)} / {row.compared}",
        first.replace("|", "\\|"),
        t(Msg.EVAL_SECONDS, seconds=round(row.duration_s)),
        row.commit[:SHORT_COMMIT],
    ]
    return "| " + " | ".join(cells) + " |"


def _shown(value: Value) -> str:
    if value is MISSING:
        return t(Msg.TWIN_VALUE_MISSING)
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    text = text.replace("\n", " ")
    return text if len(text) <= _SHOWN_VALUE else text[: _SHOWN_VALUE - 1] + "…"


# --- the JSON copy ------------------------------------------------------------------------


def reach_lines(where: Reach) -> list[str]:
    """Where the base's runs went, and a warning when the inputs reached nothing (ADR-0049)."""
    if not where.scenes:
        return []
    shown = [
        t(Msg.TWIN_REACH_SCENE, scene=scene, count=count, runs=where.runs)
        for scene, count in where.scenes[:_SHOWN_SCENES]
    ]
    if len(where.scenes) > _SHOWN_SCENES:
        shown.append(t(Msg.TWIN_REACH_MORE, count=len(where.scenes) - _SHOWN_SCENES))
    lines = [
        t(
            Msg.TWIN_REACH,
            scenes=t(Msg.REPORT_LIST_SEP).join(shown),
            left=where.left_start,
            runs=where.runs,
        )
    ]
    if where.idle:
        lines.append(t(Msg.TWIN_REACH_STUCK, scene=where.scenes[0][0], spread=where.spread))
        if where.findings:
            lines.append(findings_line(where))
    return lines


def findings_line(where: Reach) -> str:
    """What the watchers saw in the base's runs, most first (ADR-0049)."""
    seen = [
        t(Msg.TWIN_REACH_SCENE, scene=_cut(detail), count=count, runs=where.runs)
        for detail, count in where.findings
    ]
    return t(Msg.TWIN_REACH_FINDINGS, findings=t(Msg.REPORT_LIST_SEP).join(seen))


def _cut(text: str) -> str:
    text = text.replace("\n", " ")
    return text if len(text) <= _SHOWN_FINDING else text[: _SHOWN_FINDING - 1] + "…"


def _reach_json(where: Reach | None) -> dict[str, object] | None:
    if where is None:
        return None
    return {
        "runs": where.runs,
        "left_start": where.left_start,
        "scenes": [[scene, count] for scene, count in where.scenes],
        "spread": where.spread,
        "idle": where.idle,
        "findings": [[detail, count] for detail, count in where.findings],
    }


def dump_result(result: TwinResult) -> str:
    data = {
        "schema": RESULT_SCHEMA,
        "stamp": result.stamp,
        "nightplay_commit": result.nightplay_commit,
        "base": result.base,
        "base_commit": result.base_commit,
        "runs": result.runs,
        "noise": sorted(result.noise.keys),
        "unsteady": list(result.unsteady),
        "keys": keys_json(result.keys),
        "self_check": _branch_json(result.self_check) if result.self_check else None,
        "branches": [_branch_json(row) for row in result.branches],
        "notes": list(result.notes),
        "retried_imports": list(result.retried_imports),
        "reach": _reach_json(result.reach),
    }
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def _branch_json(row: BranchTwin) -> dict[str, object]:
    return {
        "branch": row.branch,
        "commit": row.commit,
        "found": row.found,
        "found_unasserted": row.found_unasserted,
        "later": row.later,
        "found_by_watcher": row.found_by_watcher,
        "verdict": row.verdict.value,
        "suspect_without_tests": row.suspect_without_tests,
        "change": row.change,
        "tuned": list(row.tuned),
        "hits": hits_json(row.hits),
        "control_keys": list(row.control_keys),
        "control": _control_json(row.control),
        "watchers": list(row.watchers),
        "shape": row.shape.value,
        "compared": row.compared,
        "unpaired": list(row.unpaired),
        "unrepeated": list(row.unrepeated),
        "moved": [finding.run for finding in row.moved],
        "duration_s": round(row.duration_s, 1),
        "notes": list(row.notes),
        **({"reruns": row.reruns} if row.reruns else {}),
        "findings": [
            {
                "run": finding.run,
                "shape": finding.shape.value,
                "frame": finding.frame,
                "keys": finding.keys,
                "failed_test": finding.failed_test,
                "strong_keys": list(finding.strong_keys),
                "open_keys": list(finding.open_keys),
                "echoed": finding.echoed,
                "controlled": finding.controlled,
                "moving_keys": list(finding.moving_keys),
                "evidence": [
                    {
                        "key": item.key,
                        "shape": item.shape.value,
                        "frame": item.frame,
                        "base": _json(item.base),
                        "other": _json(item.other),
                        "moving": item.moving,
                        **({"seen": dict(finding.seen).get(item.key, 0)} if row.reruns else {}),
                    }
                    for item in finding.evidence
                ],
            }
            for finding in row.findings
        ],
    }


def _control_json(control: BranchTwin | None) -> dict[str, object] | None:
    """What a control twin showed against the base: only the keys, run by run."""
    if control is None:
        return None
    return {
        "compared": control.compared,
        "unpaired": list(control.unpaired),
        "findings": [
            {
                "run": finding.run,
                "shape": finding.shape.value,
                "strong_keys": list(finding.strong_keys),
            }
            for finding in control.findings
        ],
    }


def _json(value: Value) -> object:
    return repr(MISSING) if value is MISSING else value
