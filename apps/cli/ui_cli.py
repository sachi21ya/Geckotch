"""``nightplay ui``: the checks of one game in the browser (ADR-0090).

The page is served on 127.0.0.1 only and opened in the default browser. It lists the checks
already made (the twin results of this game's work folder), shows one check's changed values
with the triage's answers, and has one button: check the last commit (HEAD~1 against HEAD),
the same check the Geckotch MCP tool starts, in the background, one per game at a time.
"""

from __future__ import annotations

import contextlib
import os
import secrets
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

import typer

from apps.cli.godot_project import find_game
from apps.cli.init import TAPES_CONFIG
from apps.cli.observe_quick import FOLDER, RUN_FILE, TESTS
from apps.cli.record_run import record_running, record_start, record_status
from apps.cli.run import ExitCode
from apps.cli.setup_note import no_setup
from apps.cli.twin_quick import CONFIG, GLUE
from apps.cli.ui_status import current_kind, page_start, page_status
from apps.mcp.geckotch_tools import (
    Kind,
    check_running,
    check_start,
    make_tests_start,
    observe_start,
    work_place,
)
from apps.ui.app import ConsentHooks, MakeHooks, RecordHooks, UiApp
from apps.ui.feedback_store import FeedbackStore
from apps.ui.tapes import TapeShelf
from core.i18n import Msg, t
from core.ports import BackgroundPort, WorkspaceError
from core.ports_ui import BrowserPort, LocalServerPort
from core.tape.config import TapeConfigError, load_tape_config

FEEDBACK = "feedback"  # in the game's nightplay\ folder, beside its settings
RESULTS = "twin"  # beside the check's folder: where twin writes its tables and their JSON
OBSERVED = Path(FOLDER) / "results"  # beside it too: observe's (apps/cli/observe_quick.py)
PORT_FILE = "ui-port.txt"  # in the game's nightplay\ folder: the port of last time (PM rc6)


@dataclass(frozen=True)
class UiOptions:
    project: Path
    port: int = 0
    open_browser: bool = True


def execute_ui(
    options: UiOptions,
    *,
    server: LocalServerPort,
    browser: BrowserPort,
    background: BackgroundPort,
    environ: Mapping[str, str] = os.environ,
    echo: Callable[[str], None],
    place: Callable[[Path], Path] | None = None,
) -> int:
    root = find_game(options.project) or options.project.resolve()  # one rule (PM 11/27)
    if not (root / GLUE / CONFIG).is_file():
        echo(no_setup(root))
        return ExitCode.DEFINITION
    where = place or (lambda p: work_place(p, environ, "twin"))
    try:
        results = where(root).parent / RESULTS
    except WorkspaceError:
        echo(t(Msg.TWIN_QUICK_NOT_GIT, path=str(root)))
        return ExitCode.DEFINITION
    remembered = root / GLUE / PORT_FILE
    try:
        port = _bind(server, options.port, remembered)
    except OSError as error:
        echo(t(Msg.UI_BIND_FAILED, detail=str(error)))
        return ExitCode.ENVIRONMENT
    with contextlib.suppress(OSError):  # only a convenience: the next one takes a new port
        remembered.write_text(f"{port}\n", encoding="utf-8")
    origin = f"http://127.0.0.1:{port}"
    project = str(root)

    def started(kind: Kind) -> Callable[[], bool]:
        return lambda: check_running(project, background=background, environ=environ,
                                     place=place, kind=kind)  # fmt: skip

    def start() -> str:  # with the tests made by v6's writer (ADR-0121)
        return page_start(
            start=lambda: observe_start(project, "HEAD~1", "HEAD", background=background,
                                        environ=environ, place=place),
            started=started("observe"),
        )  # fmt: skip

    def old_way() -> str:
        return page_start(
            start=lambda: check_start(project, "HEAD~1", "HEAD", background=background,
                                      environ=environ, place=place),
            started=started("twin"),
        )  # fmt: skip

    def make() -> str:
        said = make_tests_start(project, "HEAD", background=background, environ=environ,
                                place=place)  # fmt: skip
        return t(Msg.UI_MAKE_STARTED) if started("make")() else said

    def status() -> tuple[bool, str]:
        kind = current_kind(project, background=background, environ=environ, place=place)
        return page_status(project, background=background, environ=environ, place=place,
                           kind=kind)  # fmt: skip

    v6 = MakeHooks(ready=(root / TESTS / RUN_FILE).is_file, make=make, old_way=old_way)

    feedback = FeedbackStore(root / GLUE / FEEDBACK, results)  # ADR-0092: stays on this PC
    record = _record_hooks(root, results.parent, background, environ)
    tapes = TapeShelf(root, results)  # the recorded plays (PM 11/27)

    def doctor() -> list[str]:  # the page's "この PC を確かめる" (ADR-0102)
        from adapters.host_system.doctor import SystemDoctor
        from apps.cli.doctor import execute_doctor

        lines: list[str] = []
        execute_doctor(root, port=SystemDoctor(), environ=environ, echo=lines.append)
        return lines

    app = UiApp(results=results, start_check=start, check_status=status, origin=origin,
                token=secrets.token_urlsafe(24), feedback=feedback, record=record,
                tapes=tapes, doctor=doctor, consent=_consent_hooks(results.parent),
                v6=v6, observe_results=results.parent / OBSERVED)  # fmt: skip
    url = origin + "/"
    echo(t(Msg.UI_SERVING, url=url))
    if options.open_browser and not browser.open(url):
        echo(t(Msg.UI_OPEN_FAILED))
    try:
        server.serve(app.handle)
    except KeyboardInterrupt:
        pass
    finally:
        server.stop()
    echo(t(Msg.UI_STOPPED))
    return ExitCode.OK


def _bind(server: LocalServerPort, asked: int, remembered: Path) -> int:
    """The port given; else last time's, when it is free, so a tab of last time works again
    once read anew (PM rc6); else a new one."""
    if asked:
        return server.bind(asked)
    try:
        last = int(remembered.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        last = 0
    if 0 < last < 65536:
        try:
            return server.bind(last)
        except OSError:
            pass  # taken by something else now
    return server.bind(0)


def ui_command(
    project: Annotated[Path, typer.Option("--project", help=t(Msg.UI_OPT_PROJECT))] = Path(),
    no_open: Annotated[bool, typer.Option("--no-open", help=t(Msg.UI_OPT_NO_OPEN))] = False,
    port: Annotated[int, typer.Option("--port", min=0, max=65535, help=t(Msg.UI_OPT_PORT))] = 0,
) -> None:
    """``nightplay ui`` (registered in main.py)."""
    from adapters.host_system import SystemBackground
    from adapters.host_system.browser import SystemBrowser
    from adapters.ui_http import LocalServer

    code = execute_ui(UiOptions(project=project, port=port, open_browser=not no_open),
                      server=LocalServer(), browser=SystemBrowser(),
                      background=SystemBackground(), echo=typer.echo)  # fmt: skip
    raise typer.Exit(code)


def _record_hooks(
    game: Path, place: Path, background: BackgroundPort, environ: Mapping[str, str]
) -> RecordHooks | None:
    """Recording plays from the page (PM 11/27); None when geckotch.yaml is missing or broken
    (setup writes one)."""
    try:
        config = load_tape_config((game / GLUE / TAPES_CONFIG).read_text(encoding="utf-8"),
                                  str(game / GLUE / TAPES_CONFIG))  # fmt: skip
    except (OSError, TapeConfigError):
        return None
    project = str(game)

    def start(name: str) -> str:
        return record_start(project, name, background=background, environ=environ, place=place)

    def status() -> tuple[bool, str]:
        return (record_running(background=background, place=place),
                record_status(background=background, place=place))  # fmt: skip

    return RecordHooks(start=start, status=status, starts=tuple(config.starts))


def _consent_hooks(place: Path) -> ConsentHooks:
    """The yes to triage, beside the game's checks (ADR-0121)."""
    from apps.cli.triage_consent import consented, give_consent
    from apps.ui.app import local_now

    return ConsentHooks(
        given=lambda: consented(place),
        give=lambda: give_consent(place, at=local_now().isoformat(timespec="seconds")),
    )
