"""Why a D check was gate_failed or undecided, in one line for diff_result (in a trial
Claude Code went to read the report file to learn why the gate failed). The verdict is not
changed here: this only reads the gate's record (writer/gate.json) and the report."""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, ValidationError

from apps.cli.diff_crash import GATE
from apps.cli.diff_report import base_compile_why, left_to_compare
from core.diffcheck.model import DiffReport
from core.i18n import Msg, t
from core.loop.gate import GateCheck

GATE_WHY = {"base": Msg.GECKOTCH_DIFF_WHY_BASE, "files": Msg.GECKOTCH_DIFF_WHY_FILES,
            "paths": Msg.GECKOTCH_DIFF_WHY_PATHS,
            "transcript": Msg.GECKOTCH_DIFF_WHY_TRANSCRIPT}  # fmt: skip


class _Gate(BaseModel):
    checks: list[GateCheck]


def why(report: DiffReport, writer: Path) -> str | None:
    """The line, or None when the verdict needs none."""
    if report.verdict == "gate_failed" and GATE in report.unity_crashed:  # ADR-0161 addendum 17
        reasons = [t(Msg.DIFF_WHY_UNITY_CRASHED, runs=GATE)]
    elif report.verdict == "gate_failed":
        reasons = _gate(writer / "gate.json")
    elif report.verdict == "undecided":
        reasons = _undecided(report)
    else:
        return None
    return t(Msg.GECKOTCH_DIFF_WHY, why=t(Msg.DIFF_WHY_JOIN).join(reasons))


def _gate(path: Path) -> list[str]:
    try:
        gate = _Gate.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValidationError):
        return [t(Msg.GECKOTCH_DIFF_WHY_NO_GATE, path=str(path))]
    failed = [one for one in gate.checks if not one.passed and not one.skipped]
    reasons = [t(GATE_WHY[one.name], detail=one.detail) if one.name in GATE_WHY
               else t(Msg.GECKOTCH_DIFF_WHY_OTHER, name=one.name, detail=one.detail)
               for one in failed]  # fmt: skip
    return reasons or [t(Msg.GECKOTCH_DIFF_WHY_NO_GATE, path=str(path))]


def _undecided(report: DiffReport) -> list[str]:
    runs = report.judge["runs"] if report.judge else []
    reasons: list[str] = []
    for one in report.undecided:
        if one == "after_not_run":
            numbers = [str(n) for n, run in enumerate(runs if isinstance(runs, list) else [],
                                                       start=1)
                       if isinstance(run, dict) and run.get("not_run")]  # fmt: skip
            reasons.append(t(Msg.GECKOTCH_DIFF_WHY_NOT_RUN, runs=", ".join(numbers) or "?"))
        elif one == "short_runs":
            names = ", ".join(run.run for run in report.short_runs) or "?"
            reasons.append(t(Msg.GECKOTCH_DIFF_WHY_SHORT, runs=names))
        elif one == "none_observed":
            reasons.append(t(Msg.GECKOTCH_DIFF_WHY_NONE_OBSERVED))
        elif one == "unity_crashed":
            reasons.append(t(Msg.DIFF_WHY_UNITY_CRASHED, runs=", ".join(report.unity_crashed)))
        elif one == "base_compile_error":  # ADR-0161 addendum 19
            reasons.append(base_compile_why(report))
        elif one == "lfs_missing":  # ADR-0161 addendum 28
            reasons.append(t(Msg.DIFF_WHY_LFS_MISSING, files=", ".join(report.lfs_missing)))
        elif one == "editmode_destroy":  # ADR-0161 addendum 23
            reasons.append(t(Msg.DIFF_WHY_EDITMODE, tests=", ".join(report.editmode_tests)))
        elif one == "few_steady":
            steady, total = left_to_compare(report)
            reasons.append(t(Msg.GECKOTCH_DIFF_WHY_FEW_STEADY, steady=steady, total=total))
        else:
            reasons.append(t(Msg.GECKOTCH_DIFF_WHY_NONE_DEFINED, files=len(report.files)))
    return reasons
