"""diff_result, the MCP tool that reads what D's background run left (ADR-0146).

``nightplay diff`` writes report.md and report.json in a folder of its own; the background run
(apps/cli/check_run.py) keeps report.md's path in the state file. This tool reads report.json
back through its pydantic model and says it shortly, as Claude reads it best: the verdict and
the report's own sentence for it, the values that changed (five at most), the runs that lost
tests, the SCRIPT ERRORs only the after version showed, where the report is, and what the AI
cost. The judge is ``nightplay diff``'s: nothing here weighs anything again.

When D failed (an exit code other than 0, or a run that vanished) the answer ends with the note
the person pastes into an X DM or a mail (ADR-0148), kept whole in the 20 lines.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path

from pydantic import ValidationError

from apps.cli.diff_report import (
    dropped_lines,
    module_hint,
    red_listing,
    set_apart_lines,
    verdict,
)
from apps.cli.diff_twice import told, try_line
from apps.cli.fail_note import (
    facts_note,
    last_error,
    report_error,
    stage_of,
    warned_of,
    writer_of,
)
from apps.cli.value_line import value_line
from apps.mcp.diff_why import why
from apps.mcp.geckotch_tools import LOG_LINES, state_file, work_place
from apps.mcp.tools import MAX_LINES, PROJECT_ENV
from core.check.state import CheckState, CheckStateError, Phase, phase, read_state, tail
from core.diffcheck.model import DiffReport
from core.i18n import Msg, t
from core.ports import BackgroundPort, DoctorPort, WorkspaceError

SHOWN = 5  # changed values, as the report shows them
LISTED = 3  # runs that lost tests, new SCRIPT ERRORs


def diff_result(
    project: str | None,
    *,
    background: BackgroundPort,
    environ: Mapping[str, str] = os.environ,
    place: Callable[[Path], Path] | None = None,
    now: Callable[[], str] = lambda: datetime.now().isoformat(timespec="seconds"),
    probe: DoctorPort | None = None,
    home: str | None = None,
    system: str | None = None,
) -> str:
    chosen = project or environ.get(PROJECT_ENV)
    if not chosen:
        return t(Msg.MCP_NO_PROJECT, env=PROJECT_ENV)
    root = Path(chosen).resolve()
    try:
        folder = (place or (lambda p: work_place(p, environ, "diff")))(root)
    except WorkspaceError:
        return t(Msg.TWIN_QUICK_NOT_GIT, path=str(root))
    target = state_file(folder)
    if not target.is_file():
        return t(Msg.GECKOTCH_DIFF_NONE)
    try:
        state = read_state(target.read_text(encoding="utf-8"))
    except CheckStateError as error:
        return t(Msg.GECKOTCH_CHECK_BAD_STATE, path=str(target), detail=str(error).splitlines()[0])
    alive = state.pid is not None and background.alive(state.pid)
    where = phase(state, alive=alive)
    if where is Phase.RUNNING:
        return t(Msg.GECKOTCH_DIFF_NOT_YET, before=state.base, after=state.head,
                 minutes=_minutes(state.started_at, now()))  # fmt: skip
    log = _text(Path(state.log))
    said = log.splitlines()

    def note(code: int | None, stage: str, error: str) -> list[str]:
        port = probe if probe is not None else _probe()
        return facts_note(root, code=code, stage=stage, error=error, port=port,
                          environ=environ, home=home, system=system,
                          warned=warned_of(said))  # fmt: skip

    if where is Phase.LOST:
        lost = note(None, stage_of(said, None), t(Msg.FAIL_NOTE_LOST))
        return _cut([t(Msg.GECKOTCH_CHECK_LOST, log=state.log), *tail(log, LOG_LINES)], lost)
    if state.table is None:
        head = t(Msg.GECKOTCH_DIFF_NO_REPORT, code=state.exit_code, log=state.log)
        failed = state.exit_code not in (0, None)
        told_it = note(state.exit_code, stage_of(said, state.exit_code), last_error(said))
        return _cut([head, *tail(log, LOG_LINES)], told_it if failed else [])
    return _short(state, Path(state.table), note)


def _probe() -> DoctorPort:
    from adapters.host_system.doctor import SystemDoctor

    return SystemDoctor()


def _short(
    state: CheckState, table: Path, note: Callable[[int | None, str, str], list[str]]
) -> str:
    kept = table.parent / "report.json"
    try:
        report = DiffReport.model_validate_json(kept.read_text(encoding="utf-8"))
    except (OSError, ValidationError) as error:
        detail = str(error).splitlines()[0]
        return t(Msg.GECKOTCH_DIFF_BAD_REPORT, path=str(kept), detail=detail)
    writer = writer_of(report, table)  # written twice (ADR-0147): the answering try's
    said = verdict(report, writer)
    lines = [t(Msg.GECKOTCH_DIFF_VERDICT, verdict=report.verdict, code=state.exit_code), said]
    reason = why(report, writer)  # gate_failed and undecided
    if reason:
        lines.append(reason)
    hint = module_hint(report)  # a build support missing (ADR-0161 addendum 26)
    if hint:
        lines.append(hint)
    lines += dropped_lines(report)  # code the players never get, taken out (addendum 32)
    if report.lfs_pointers:  # as the report (ADR-0160)
        lines.append(t(Msg.DIFF_LFS_POINTERS))
    told_it: list[str] = []
    if state.exit_code not in (0, None):  # the note to paste, as the CLI's
        told_it = note(state.exit_code, *report_error(report, table))
    if report.tries:  # each try's answer, so a "same" hides no other answer
        lines.append(t(Msg.GECKOTCH_DIFF_TWICE, which=told(report.notified_by)))
        lines += [try_line(one, table.parent) for one in report.tries]
    runs = report.judge["runs"] if report.judge else []
    first = runs[0] if isinstance(runs, list) and runs else None
    listed = red_listing(report)  # a change: red values first (ADR-0158)
    if listed is not None:
        if report.red_values:
            lines.append(t(Msg.DIFF_RED_MARK, red=report.red_values, total=listed[0]))
        lines.append(t(Msg.GECKOTCH_DIFF_VALUES, count=listed[0], shown=len(listed[1])))
        lines += ["- " + value_line(key, before, after, tag, ticks=False)
                  for key, before, after, tag in listed[1]]  # fmt: skip
    elif isinstance(first, dict) and first.get("differences"):
        shown = first.get("shown") or []
        assert isinstance(shown, list)
        lines.append(t(Msg.GECKOTCH_DIFF_VALUES, count=first["differences"],
                       shown=min(len(shown), SHOWN)))  # fmt: skip
        lines += ["- " + value_line(key, before, after, ticks=False)
                  for key, before, after in shown[:SHOWN]]  # fmt: skip
    lines += set_apart_lines(report, ticks=False)  # ADR-0161 addendum 23
    lines += ["- " + t(Msg.DIFF_SHORT_RUN, run=s.run, defined=s.defined, reported=s.reported)
              for s in report.short_runs[:LISTED]]  # fmt: skip
    lines += ["- " + t(Msg.DIFF_ERROR, text=e.text, runs=e.runs, total=report.after_runs)
              for e in report.new_errors[:LISTED]]  # fmt: skip
    lines.append(t(Msg.GECKOTCH_DIFF_REPORT, path=str(table)))
    if report.cost_usd is None:
        lines.append(t(Msg.DIFF_COST_UNKNOWN))
    else:
        lines.append(t(Msg.GECKOTCH_DIFF_COST, cost=f"{report.cost_usd:.2f}",
                       minutes=f"{report.writer_minutes:g}"))  # fmt: skip
    return _cut(lines, told_it)


def _text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _minutes(start: str, end: str) -> str:
    try:
        seconds = (datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds()
    except ValueError:
        return "?"
    return str(int(seconds // 60))


def _cut(lines: list[str], note: list[str] | None = None) -> str:
    """The first lines that fit beside the note, which is kept whole."""
    kept = note or []
    return "\n".join([*lines[: MAX_LINES - len(kept)], *kept])
