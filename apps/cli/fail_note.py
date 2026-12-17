"""The note ``nightplay diff`` and diff_result give when D failed (ADR-0148).

core/diffcheck/fail_note.py words it; this gathers the facts on this PC through DoctorPort, as
``nightplay doctor`` does: Geckotch's commit (the VERSION file of an unzipped copy, else git),
``claude --version``, and ``--version`` of the Godot D uses (NIGHTPLAY_GODOT, else the one the
settings name; nothing when that is missing). The stage is the last of D's own lines said
(the ones diff_status waits by), the error the last line said before where the report is.
When a report was written, the stage and the error come from it, as diff_result says them:
the why line of a failed gate or an undecided run, else the verdict's sentence.
Nothing is sent anywhere.
"""

from __future__ import annotations

import os
import platform
import re
from collections.abc import Mapping, Sequence
from pathlib import Path

from pydantic import ValidationError
from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError

from apps.cli.diff_judge import writer_name
from apps.cli.diff_report import verdict
from apps.cli.godot_project import GLUE_FOLDER, GODOT_ENV, PROJECT_FILE
from apps.mcp.diff_why import why
from core.diffcheck.fail_note import FailFacts, fail_note
from core.diffcheck.model import DiffReport
from core.i18n import Msg, t
from core.ports import DoctorPort

NIGHTPLAY_ROOT = Path(__file__).resolve().parents[2]
VERSION = "VERSION"  # the commit a handed-out zip was made from (apps/dist.py)
STOPPED = 130  # Ctrl+C, as a shell says it

_FIELDS = {Msg.DIFF_WRITING: ("before", "after", "minutes"),
           Msg.WRITE_DONE: ("files", "minutes", "killed", "path"),
           Msg.WRITE_GATE_DONE: ("result", "failed", "path"),
           Msg.DIFF_RUNNING: ("name", "ref", "count"),
           Msg.EVAL_SAVED: ("path",),
           Msg.DIFF_SHORT_RUN: ("run", "defined", "reported"),
           Msg.DIFF_GIT_WARNED: ("count", "head")}  # fmt: skip
# the stage a failure stopped at, by the last of these lines: the gate's end is still the gate
# (the runs say their own start), unlike diff_status's wait
_STOPPED_AT = ((Msg.DIFF_RUNNING, Msg.GECKOTCH_DIFF_STAGE_RUNS),
               (Msg.WRITE_GATE_DONE, Msg.GECKOTCH_DIFF_STAGE_GATE),
               (Msg.WRITE_DONE, Msg.GECKOTCH_DIFF_STAGE_GATE),
               (Msg.DIFF_WRITING, Msg.GECKOTCH_DIFF_STAGE_WRITER))  # fmt: skip
NO_TESTS = 5  # apps/cli/diff.py's DiffExit.NO_TESTS: the writer's end, the gate never ran
_MARK = "\x00"
# the stage a report's verdict stopped at; the others reached the runs
REPORT_STAGES = {"gate_failed": Msg.GECKOTCH_DIFF_STAGE_GATE,
                 "no_tests": Msg.GECKOTCH_DIFF_STAGE_WRITER}  # fmt: skip


def line_pattern(key: Msg) -> re.Pattern[str]:
    """One of D's lines as the i18n resources write it, each field any text."""
    pieces = t(key, **dict.fromkeys(_FIELDS[key], _MARK)).split(_MARK)
    return re.compile("^" + ".*?".join(re.escape(piece) for piece in pieces) + "$")


def stage_of(lines: Sequence[str], code: int | None) -> str:
    if code == NO_TESTS:
        return t(Msg.GECKOTCH_DIFF_STAGE_WRITER)
    patterns = [(line_pattern(key), stage) for key, stage in _STOPPED_AT]
    for line in reversed([one for said in lines for one in said.splitlines()]):
        for pattern, stage in patterns:
            if pattern.match(line.strip()):
                return t(stage)
    return t(Msg.GECKOTCH_DIFF_STAGE_START)


def last_error(lines: Sequence[str]) -> str:
    """The last line said, past where the report is, the runs that lost tests and git's
    warnings (the note has those on their own)."""
    skipped = [line_pattern(key) for key in (Msg.EVAL_SAVED, Msg.DIFF_SHORT_RUN,
                                             Msg.DIFF_GIT_WARNED)]  # fmt: skip
    for line in reversed([one.strip() for said in lines for one in said.splitlines()]):
        if line and not any(pattern.match(line) for pattern in skipped):
            return line
    return ""


def writer_of(report: DiffReport, table: Path) -> Path:
    """The writer whose answer the verdict is: the try's, when written twice (ADR-0147), and
    the second writer's, when the gate failed the first one's tests (ADR-0150)."""
    chosen = [one.report for one in report.tries if one.verdict == report.verdict and one.report]
    name = writer_name(report)
    return Path(chosen[0]).parent / name if chosen else table.parent / name


def report_error(report: DiffReport, table: Path) -> tuple[str, str]:
    """The stage and the error of a failed D that wrote ``table``: the why line's reason,
    else the verdict's sentence."""
    writer = writer_of(report, table)
    reason = why(report, writer)
    error = reason.removeprefix(t(Msg.GECKOTCH_DIFF_WHY, why="")) if reason else None
    stage = t(REPORT_STAGES.get(report.verdict, Msg.GECKOTCH_DIFF_STAGE_RUNS))
    return stage, error or verdict(report, writer)


def warned_of(lines: Sequence[str]) -> str:
    """The first of git archive's warning lines said, or nothing."""
    pattern = line_pattern(Msg.DIFF_GIT_WARNED)
    said = (one.strip() for line in lines for one in line.splitlines())
    return next((line for line in said if pattern.match(line)), "")


def said_error(lines: Sequence[str], code: int | None) -> tuple[str, str]:
    """The stage and the error from what ``nightplay diff`` said: from its report when it
    named one that can be read, else from its lines."""
    saved = line_pattern(Msg.EVAL_SAVED)
    prefix = t(Msg.EVAL_SAVED, path="")
    tables = [
        one.strip() for said in lines for one in said.splitlines() if saved.match(one.strip())
    ]
    if tables:
        table = Path(tables[-1][len(prefix) :])
        try:
            text = (table.parent / "report.json").read_text(encoding="utf-8")
            return report_error(DiffReport.model_validate_json(text), table)
        except (OSError, ValidationError):
            pass
    return stage_of(lines, code), last_error(lines)


def facts_note(
    project: Path,
    *,
    code: int | None,
    stage: str,
    error: str,
    port: DoctorPort,
    environ: Mapping[str, str] = os.environ,
    root: Path = NIGHTPLAY_ROOT,
    home: str | None = None,
    system: str | None = None,
    warned: str = "",
) -> list[str]:
    facts = FailFacts(version=_version(root, port), system=system or platform.platform(),
                      godot=_godot(project, environ, port), claude=_claude(port), code=code,
                      stage=stage, error=error, warned=warned)  # fmt: skip
    return fail_note(facts, home=home if home is not None else str(Path.home()))


def _version(root: Path, port: DoctorPort) -> str | None:
    shipped = root / VERSION
    if shipped.is_file():  # first: an unzipped copy may sit inside another repository
        return shipped.read_text(encoding="utf-8").strip() or None
    code, said = port.run(["git", "-C", str(root), "rev-parse", "--short", "HEAD"])
    return said.strip() or None if code == 0 else None


def _claude(port: DoctorPort) -> str | None:
    code, said = port.run(["claude", "--version"])
    return said.strip().splitlines()[0] if code == 0 and said.strip() else None


def _godot(project: Path, environ: Mapping[str, str], port: DoctorPort) -> str | None:
    named = environ.get(GODOT_ENV) or _named(project)
    if not named:
        return t(Msg.FAIL_NOTE_GODOT_NONE)
    if not Path(named).is_file():
        return t(Msg.FAIL_NOTE_GODOT_MISSING, path=named)
    code, said = port.run([named, "--headless", "--version"])
    return said.strip().splitlines()[-1] if code == 0 and said.strip() else None


def _named(project: Path) -> str | None:
    """godot.executable of the settings, read loosely: a failure may be a broken file."""
    try:
        text = (project / GLUE_FOLDER / PROJECT_FILE).read_text(encoding="utf-8")
        data = YAML(typ="safe").load(text)
    except (OSError, YAMLError, ValueError):
        return None
    godot = data.get("godot") if isinstance(data, dict) else None
    named = godot.get("executable") if isinstance(godot, dict) else None
    return str(named) if named else None
