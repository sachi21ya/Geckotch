"""The Geckotch MCP tools, without the MCP plumbing (ADR-0065).

A check plays two versions of the game side by side (the quick twin, ADR-0050) and
takes 5 to 15 minutes, longer than an agent's tool call may wait. check_start writes
a state file and starts the body (apps/cli/check_run.py) in a process of its own, then
returns; check_status reads the state file. One check per game at a time: a start
while one runs answers with that run's state instead.

observe_start and observe_status do the same for the AI tests an agent wrote into
nightplay/ai_tests/ (apps/cli/observe_quick.py); observe_setup tells it how to write them.
diff_start and diff_status do it for D's ``nightplay diff`` (ADR-0146); its result is read by
apps/mcp/diff_result.py.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path
from typing import Literal

from adapters.vcs_git import PrivateClone
from apps.cli.godot_project import ProjectError, find_game, load_godot_project
from apps.cli.observe_quick import RUN_FILE, TESTS
from apps.cli.replay_check import summary
from apps.cli.setup_note import no_setup
from apps.cli.triage_consent import consented
from apps.cli.twin_quick import CONFIG, GLUE, default_place
from apps.cli.unity_project import engine_of
from apps.mcp.diff_wait import ask_again
from apps.mcp.tools import MAX_LINES, PROJECT_ENV
from core.check.state import CheckState, CheckStateError, Phase, phase, read_state, tail
from core.i18n import Msg, t
from core.ports import BackgroundPort, WorkspaceError
from core.schema import DefinitionError

Kind = Literal["twin", "observe", "make", "diff"]
FOLDERS: dict[Kind, str] = {"twin": "check", "observe": "observe-check", "make": "make-tests",
                            "diff": "diff-check"}  # fmt: skip
STARTED: dict[Kind, Msg] = {
    "twin": Msg.GECKOTCH_CHECK_STARTED,
    "observe": Msg.GECKOTCH_OBSERVE_STARTED,
    "make": Msg.GECKOTCH_MAKE_STARTED,
    "diff": Msg.GECKOTCH_DIFF_STARTED,
}
NONE: dict[Kind, Msg] = {
    "twin": Msg.GECKOTCH_CHECK_NONE,
    "observe": Msg.GECKOTCH_OBSERVE_NONE,
    "make": Msg.GECKOTCH_MAKE_NONE,
    "diff": Msg.GECKOTCH_DIFF_NONE,
}
HELPER = Path(__file__).resolve().parents[2] / "godot_addon" / "observe" / "np_observe.gd"
LOG_LINES = 10
HERE = Path(__file__).resolve().parents[2]  # NightPlay's own folder: `-m apps...` runs from it


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def work_place(project: Path, environ: Mapping[str, str], kind: Kind = "twin") -> Path:
    """The check's folder: inside the quick twin's work folder of this game's repository."""
    return default_place(PrivateClone.toplevel(project), environ) / FOLDERS[kind]


def state_file(place: Path) -> Path:
    return place / "state.json"


def check_start(
    project: str | None,
    base: str = "HEAD~1",
    head: str = "HEAD",
    *,
    background: BackgroundPort,
    environ: Mapping[str, str] = os.environ,
    place: Callable[[Path], Path] | None = None,
    now: Callable[[], str] = _now,
) -> str:
    return _start("twin", project, base, head, background, environ, place, now)


def observe_start(
    project: str | None,
    base: str = "HEAD~1",
    head: str = "HEAD",
    *,
    background: BackgroundPort,
    environ: Mapping[str, str] = os.environ,
    place: Callable[[Path], Path] | None = None,
    now: Callable[[], str] = _now,
) -> str:
    return _start("observe", project, base, head, background, environ, place, now)


def diff_start(
    project: str | None,
    before: str = "HEAD~1",
    after: str = "HEAD",
    *,
    background: BackgroundPort,
    environ: Mapping[str, str] = os.environ,
    place: Callable[[Path], Path] | None = None,
    now: Callable[[], str] = _now,
    twice: bool = False,
    retry_gate: bool | None = None,
    drop_editor: bool = True,
    add_test_framework: bool = True,
) -> str:
    """D's ``nightplay diff`` for ``before`` and ``after``, in the background (ADR-0146);
    ``twice``: two writers apart (ADR-0147); ``retry_gate``: tests the gate failed written once
    more (ADR-0150); None: on for Unity, off for Godot (ADR-0161 addendum 27);
    ``drop_editor``: code the players never get taken out when only it does not compile
    (Unity, ADR-0161 addendum 32); ``add_test_framework``: the Test Framework the Editor ships
    added to the copies when the project does not list it (Unity, ADR-0161 addendum 33)."""
    return _start("diff", project, before, after, background, environ, place, now, twice=twice,
                  retry_gate=retry_gate, drop_editor=drop_editor,
                  add_test_framework=add_test_framework)  # fmt: skip


def diff_status(
    project: str | None,
    *,
    background: BackgroundPort,
    environ: Mapping[str, str] = os.environ,
    place: Callable[[Path], Path] | None = None,
    now: Callable[[], str] = _now,
) -> str:
    return _status("diff", project, background, environ, place, now)


def _start(
    kind: Kind,
    project: str | None,
    base: str,
    head: str,
    background: BackgroundPort,
    environ: Mapping[str, str],
    place: Callable[[Path], Path] | None,
    now: Callable[[], str],
    *,
    twice: bool = False,
    retry_gate: bool | None = None,
    drop_editor: bool = True,
    add_test_framework: bool = True,
) -> str:
    chosen = project or environ.get(PROJECT_ENV)
    if not chosen:
        return t(Msg.MCP_NO_PROJECT, env=PROJECT_ENV)
    root = find_game(Path(chosen)) or Path(chosen).resolve()  # one rule (PM 11/27)
    if not (root / GLUE / CONFIG).is_file():
        return no_setup(root)
    tests = root / TESTS / RUN_FILE
    if kind == "observe" and (root / "project.godot").is_file() and not tests.is_file():
        return t(Msg.OBSERVE_QUICK_NO_TESTS, path=str(tests))
    try:
        folder = (place or (lambda p: work_place(p, environ, kind)))(root)
    except WorkspaceError:
        return t(Msg.TWIN_QUICK_NOT_GIT, path=str(root))
    target = state_file(folder)
    current = _read(target)
    if isinstance(current, str):
        return current
    if current is not None and phase(current, alive=_alive(background, current)) is Phase.RUNNING:
        return "\n".join(
            [t(Msg.GECKOTCH_CHECK_ALREADY), _describe(current, background, target, now)]
        )
    folder.mkdir(parents=True, exist_ok=True)
    log = folder / "log.txt"
    log.unlink(missing_ok=True)
    # the person's yes on the page, kept beside the game's checks (ADR-0121)
    triage = kind == "observe" and consented(folder.parent)
    state = CheckState(
        kind=kind,
        project=str(root),
        base=base,
        head=head,
        started_at=now(),
        log=str(log),
        triage=triage,
        twice=twice,
        retry_gate=retry_gate,
        drop_editor=drop_editor,
        add_test_framework=add_test_framework,
    )
    target.write_text(state.to_text(), encoding="utf-8")
    command = [sys.executable, "-m", "apps.cli.check_run", str(target)]
    try:
        pid = background.start(command, log=log, cwd=HERE)
    except OSError as error:
        target.unlink(missing_ok=True)
        return t(Msg.GECKOTCH_CHECK_START_FAILED, detail=str(error))
    latest = _read(target)
    if isinstance(latest, CheckState) and latest.exit_code is None:
        target.write_text(latest.model_copy(update={"pid": pid}).to_text(), encoding="utf-8")
    key = Msg.GECKOTCH_DIFF_STARTED_TWICE if twice else STARTED[kind]  # 10-40 minutes
    if kind == "diff" and engine_of(root) == "unity":  # Unity's own minutes (ADR-0161)
        key = Msg.GECKOTCH_DIFF_STARTED_TWICE_UNITY if twice else Msg.GECKOTCH_DIFF_STARTED_UNITY
    started = t(key, base=base, head=head, ref=head, log=str(log))
    if kind == "observe" and not triage:
        return started + "\n" + t(Msg.GECKOTCH_OBSERVE_NO_TRIAGE)
    return started


def check_status(
    project: str | None,
    *,
    background: BackgroundPort,
    environ: Mapping[str, str] = os.environ,
    place: Callable[[Path], Path] | None = None,
    now: Callable[[], str] = _now,
) -> str:
    return _status("twin", project, background, environ, place, now)


def check_running(
    project: str,
    *,
    background: BackgroundPort,
    environ: Mapping[str, str] = os.environ,
    place: Callable[[Path], Path] | None = None,
    kind: Kind = "twin",
) -> bool:
    """Whether this game's check (or ``kind``'s work) runs now (``nightplay ui``, ADR-0090)."""
    root = Path(project).resolve()
    try:
        folder = (place or (lambda p: work_place(p, environ, kind)))(root)
    except WorkspaceError:
        return False
    current = _read(state_file(folder))
    if not isinstance(current, CheckState):
        return False
    return phase(current, alive=_alive(background, current)) is Phase.RUNNING


def observe_status(
    project: str | None,
    *,
    background: BackgroundPort,
    environ: Mapping[str, str] = os.environ,
    place: Callable[[Path], Path] | None = None,
    now: Callable[[], str] = _now,
) -> str:
    return _status("observe", project, background, environ, place, now)


def make_tests_start(
    project: str | None,
    ref: str = "HEAD",
    *,
    background: BackgroundPort,
    environ: Mapping[str, str] = os.environ,
    place: Callable[[Path], Path] | None = None,
    now: Callable[[], str] = _now,
) -> str:
    """v6's writer and gate on the game at ``ref``, in the background (ADR-0121)."""
    return _start("make", project, ref, ref, background, environ, place, now)


def make_tests_status(
    project: str | None,
    *,
    background: BackgroundPort,
    environ: Mapping[str, str] = os.environ,
    place: Callable[[Path], Path] | None = None,
    now: Callable[[], str] = _now,
) -> str:
    return _status("make", project, background, environ, place, now)


def observe_setup(project: str | None, *, environ: Mapping[str, str] = os.environ) -> str:
    """Put np_observe.gd where the tests go and say how to write them."""
    chosen = project or environ.get(PROJECT_ENV)
    if not chosen:
        return t(Msg.MCP_NO_PROJECT, env=PROJECT_ENV)
    try:
        game = load_godot_project(find_game(Path(chosen)) or Path(chosen).resolve(),
                                  environ).game  # fmt: skip
    except (ProjectError, DefinitionError) as error:
        return str(error)
    folder = game / TESTS
    folder.mkdir(parents=True, exist_ok=True)
    helper = folder / HELPER.name
    if not helper.is_file():
        helper.write_bytes(HELPER.read_bytes())
    rules = t(Msg.GECKOTCH_OBSERVE_RULES, folder=str(folder), game=str(game))
    return t(Msg.GECKOTCH_MAKE_FIRST) + "\n" + rules  # v6's way first (ADR-0121)


def _status(
    kind: Kind,
    project: str | None,
    background: BackgroundPort,
    environ: Mapping[str, str],
    place: Callable[[Path], Path] | None,
    now: Callable[[], str],
) -> str:
    chosen = project or environ.get(PROJECT_ENV)
    if not chosen:
        return t(Msg.MCP_NO_PROJECT, env=PROJECT_ENV)
    root = Path(chosen).resolve()
    try:
        folder = (place or (lambda p: work_place(p, environ, kind)))(root)
    except WorkspaceError:
        return t(Msg.TWIN_QUICK_NOT_GIT, path=str(root))
    target = state_file(folder)
    current = _read(target)
    if isinstance(current, str):
        return current
    if current is None:
        return t(NONE[kind])
    return _describe(current, background, target, now)


def _read(target: Path) -> CheckState | str | None:
    if not target.is_file():
        return None
    try:
        return read_state(target.read_text(encoding="utf-8"))
    except CheckStateError as error:
        return t(Msg.GECKOTCH_CHECK_BAD_STATE, path=str(target), detail=str(error).splitlines()[0])


def _alive(background: BackgroundPort, state: CheckState) -> bool:
    return state.pid is not None and background.alive(state.pid)


def _describe(
    state: CheckState, background: BackgroundPort, target: Path, now: Callable[[], str]
) -> str:
    where = phase(state, alive=_alive(background, state))
    log_text = _text(Path(state.log))
    if where is Phase.RUNNING:
        minutes = _minutes(state.started_at, now())
        head = t(Msg.GECKOTCH_CHECK_RUNNING, base=state.base, head=state.head, minutes=minutes)
        if state.kind == "diff":  # when to ask again, by D's stage
            return _cut([head, ask_again(log_text), *tail(log_text, LOG_LINES)])
        return _cut([head, *tail(log_text, LOG_LINES)])
    if where is Phase.LOST:
        return _cut([t(Msg.GECKOTCH_CHECK_LOST, log=state.log), *tail(log_text, LOG_LINES)])
    if state.kind == "diff":  # its short result is diff_result's
        return t(Msg.GECKOTCH_DIFF_DONE, before=state.base, after=state.head, code=state.exit_code)
    if state.table is None:
        head = t(
            Msg.GECKOTCH_CHECK_DONE_NO_TABLE,
            base=state.base,
            head=state.head,
            code=state.exit_code,
            log=state.log,
        )
        return _cut([head, *tail(log_text, LOG_LINES)])
    head = t(
        Msg.GECKOTCH_CHECK_DONE,
        base=state.base,
        head=state.head,
        code=state.exit_code,
        table=state.table,
    )
    table = [line for line in _text(Path(state.table)).splitlines() if line.strip()]
    replay = summary(_text(Path(state.replay))) if state.replay else []
    return _cut([head, *replay, *table])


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


def _cut(lines: list[str]) -> str:
    return "\n".join(lines[:MAX_LINES])
