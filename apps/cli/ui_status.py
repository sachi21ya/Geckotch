"""What the page says of its check, in its own words (PM 11/27: the page showed the MCP's
"ask check_status" and, for a failed check, nothing at all)."""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path

from apps.cli.page_lock import waiting_for
from apps.mcp.geckotch_tools import Kind, check_running, state_file, work_place
from apps.ui.results import failed_file, read_failed, stamp_of
from core.check.state import CheckState, CheckStateError, read_state
from core.i18n import Msg, t
from core.ports import BackgroundPort, WorkspaceError

RESULTS = "twin"

__all__ = ["current_kind", "failed_file", "page_start", "page_status"]
KINDS: tuple[Kind, ...] = ("make", "observe", "twin")  # what the page starts (ADR-0121)


def page_start(*, start: Callable[[], str], started: Callable[[], bool]) -> str:
    """The check's start, said for a person; what went wrong as the MCP says it."""
    said = start()
    return t(Msg.UI_STARTED) if started() else said


def page_status(
    project: str,
    *,
    background: BackgroundPort,
    environ: Mapping[str, str] = os.environ,
    place: Callable[[Path], Path] | None = None,
    kind: Kind = "twin",
) -> tuple[bool, str]:
    root = Path(project).resolve()
    try:
        folder = (place or (lambda p: work_place(p, environ, kind)))(root)
        state = read_state(state_file(folder).read_text(encoding="utf-8"))
    except (OSError, WorkspaceError, CheckStateError, ValueError):
        return False, ""
    if check_running(project, background=background, environ=environ, place=place, kind=kind):
        holder = waiting_for(state_file(folder))
        if holder is not None:  # this PC's measuring lock is held by another (rc7)
            return True, t(Msg.UI_LOCK_WAIT, holder=holder)
        running = Msg.UI_MAKE_RUNNING_FOR if kind == "make" else Msg.UI_RUNNING_FOR
        return True, t(running, minutes=_minutes(state.started_at))
    if state.exit_code is None:
        return False, t(Msg.UI_CHECK_LOST, log=state.log)
    if kind == "make":  # v6's writer and gate (ADR-0121)
        if state.exit_code == 0:
            return False, t(Msg.UI_MAKE_DONE)
        return False, t(Msg.UI_MAKE_FAILED, log=state.log)
    if kind == "observe" and state.exit_code == 0:
        return False, t(Msg.UI_DONE)
    if state.table is not None:
        return False, t(Msg.UI_DONE)
    failed = read_failed(failed_file(folder.parent / RESULTS, stamp_of(state.started_at)))
    reason = failed.reason if failed is not None else ""
    return False, t(Msg.UI_CHECK_FAILED, reason=reason, log=state.log)


def current_kind(
    project: str,
    *,
    background: BackgroundPort,
    environ: Mapping[str, str] = os.environ,
    place: Callable[[Path], Path] | None = None,
) -> Kind:
    """The page's work to speak of: the one running, else the one started last (ADR-0121)."""
    root = Path(project).resolve()
    started: dict[Kind, str] = {}
    for kind in KINDS:
        if check_running(project, background=background, environ=environ, place=place, kind=kind):
            return kind
        try:
            folder = place(root) if place is not None else work_place(root, environ, kind)
            state: CheckState = read_state(state_file(folder).read_text(encoding="utf-8"))
        except (OSError, WorkspaceError, CheckStateError, ValueError):
            continue
        started[state.kind] = state.started_at
    return max(started, key=lambda kind: started[kind]) if started else "twin"


def _minutes(started_at: str) -> int:
    try:
        return max(
            0, int((datetime.now() - datetime.fromisoformat(started_at)).total_seconds() // 60)
        )
    except ValueError:
        return 0
