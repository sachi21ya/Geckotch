"""``nightplay setup [<game folder>]``: the second half of install.ps1 (ADR-0091).

1. The game: the folder given, else the folder it is run in when that is a game, else asked
   once. One rule (``find_game``) for setup, init, ui, twin and the MCP: the folder itself,
   its one subfolder with project.godot, or the nearest folder above. It must be in git:
   twin compares commits.
2. Godot: the one the settings name, when it is there. Otherwise (no settings, none named,
   or one gone) NIGHTPLAY_GODOT or the PATH (as init), then the usual places; the
   console build of the newest Godot 4 is taken and written in the settings. None found:
   asked once, for the exe or its folder; nothing, or a path with no Godot, stops with
   nothing written.
3. ``nightplay init`` writes nightplay\\ beside project.godot: the only thing added to the game.
4. ``nightplay ui`` opens the page, where the second step is one button.

From install.ps1 (``--install``) it asks nothing and opens no page, so the one line
comes back: it ends with two lines (ask Claude Code; ``nightplay ui`` for the page). A Godot
given (``--godot``, install.ps1's second word) wins and is written in the settings; none found
stops, saying to give it so.

Every stop says why, and the code and lines are kept (``setup_note``) before the page opens,
so ui, twin and the MCP can repeat the reason later (PM 11/27).
"""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Annotated

import typer
from ruamel.yaml import YAML

from adapters.vcs_git import PrivateClone
from apps.cli.godot_project import find_game, settings_file
from apps.cli.init import execute_init, find_godot
from apps.cli.run import ExitCode
from apps.cli.setup_unity import setup_unity, unity_game
from core.i18n import Msg, t
from core.ports import WorkspaceError
from core.ports_setup import AskPort, GodotPlacesPort
from core.schema import DefinitionError, load_project_config
from core.setup.godot_find import choose_godot

GODOT_GLOBS = ("Godot*.exe", "godot*.exe")


def game_folder(given: Path) -> Path | None:
    """The folder with project.godot (the one rule of ``find_game``)."""
    return find_game(given)


def clean(answer: str) -> str:
    """An answer as typed or pasted: no byte order mark (a PowerShell 5.1 pipe adds one),
    spaces or quotes around it."""
    return answer.replace("﻿", "").strip().strip('"').strip()


def execute_setup(
    game: str | None,
    *,
    ask: AskPort,
    places: GodotPlacesPort,
    open_ui: Callable[[Path], int],
    echo: Callable[[str], None],
    environ: Mapping[str, str] = os.environ,
    here: Path | None = None,
    record: Callable[[int, Path | None], None] = lambda code, game: None,
    godot: str | None = None,
    install: bool = False,
) -> int:
    found: list[Path] = []
    where = Path.cwd() if here is None else here
    asking: AskPort = (lambda question: "") if install else ask
    project, code = _prepare(game, asking, places, echo, environ, where, found.append,
                             godot=godot, install=install)  # fmt: skip
    record(code, found[-1] if found else None)  # before the page: it does not return
    if project is None or code != ExitCode.OK:
        return code
    if not (project / "project.godot").is_file():  # a Unity game: D only, no page (ADR-0161)
        for line in t(Msg.SETUP_INSTALL_DONE_UNITY).splitlines():
            echo(line)
        return ExitCode.OK
    if install:  # install.ps1 comes back; the page is `nightplay ui`
        for line in t(Msg.SETUP_INSTALL_DONE).splitlines():
            echo(line)
        return ExitCode.OK
    echo(t(Msg.SETUP_OPENING_UI))
    return open_ui(project)


def _prepare(
    game: str | None,
    ask: AskPort,
    places: GodotPlacesPort,
    echo: Callable[[str], None],
    environ: Mapping[str, str],
    here: Path,
    found: Callable[[Path], None],
    *,
    godot: str | None = None,
    install: bool = False,
) -> tuple[Path | None, int]:
    if game:
        answer = clean(game)
    else:
        found_here = find_game(here) or unity_game(here)
        answer = str(found_here) if found_here else clean(ask(t(Msg.SETUP_ASK_GAME)))
    if not answer:
        echo(t(Msg.SETUP_NO_GAME))
        return None, ExitCode.DEFINITION
    given = Path(answer).expanduser().resolve()
    project = game_folder(given) if given.is_dir() else None
    unity = unity_game(given) if project is None and given.is_dir() else None
    project = project or unity
    if project is None:
        echo(t(Msg.SETUP_NO_PROJECT, path=str(given)))
        return None, ExitCode.DEFINITION
    found(project)  # the note of this setup goes to its nightplay\ from here on
    try:
        PrivateClone.toplevel(project)
    except WorkspaceError:
        echo(t(Msg.SETUP_NOT_GIT, path=str(project)))
        return None, ExitCode.DEFINITION
    if unity is not None:  # no Godot to find: Unity Hub's Editor of the project's version
        return project, setup_unity(project, echo=echo, environ=environ, home=str(Path.home()))
    chosen: Path | None = None
    settings = settings_file(project)
    named = _named_godot(settings)
    if godot:  # given (install.ps1's second word): it wins, and is written
        chosen = _given_godot(clean(godot), echo)
        if chosen is None:
            return None, ExitCode.DEFINITION
        if settings.is_file():
            _name_godot(settings, chosen)
    elif named is not None and named.is_file():  # the settings' Godot is there (PM 11/27)
        echo(t(Msg.SETUP_GODOT_FOUND, path=str(named)))
    else:  # no settings, none named, or one gone: looked for and written
        chosen = _godot(ask, places, echo, environ, install=install)
        if chosen is None:
            return None, ExitCode.DEFINITION
        if settings.is_file():  # settings naming a Godot that is gone: the one found
            _name_godot(settings, chosen)
    return project, execute_init(project, godot=chosen, echo=echo, environ=environ, twin_hint=False)


def _named_godot(settings: Path) -> Path | None:
    """The executable the settings name, or None (no settings, none named, unreadable)."""
    try:
        config = load_project_config(settings.read_text(encoding="utf-8"), str(settings))
    except (OSError, DefinitionError):
        return None
    executable = config.godot.executable if config.godot is not None else None
    return Path(executable) if executable else None


def _name_godot(settings: Path, godot: Path) -> None:
    """Put ``godot`` in the settings' godot.executable, keeping everything else."""
    yaml = YAML()
    yaml.width = 4096  # a long path stays on its line
    data = yaml.load(settings.read_text(encoding="utf-8"))
    data.setdefault("godot", {})["executable"] = godot.as_posix()
    with settings.open("w", encoding="utf-8") as out:
        yaml.dump(data, out)


def _godot(
    ask: AskPort,
    places: GodotPlacesPort,
    echo: Callable[[str], None],
    environ: Mapping[str, str],
    *,
    install: bool = False,
) -> Path | None:
    known = find_godot(None, environ)
    chosen = str(known) if known else choose_godot(places.candidates(environ))
    if chosen:
        echo(t(Msg.SETUP_GODOT_FOUND, path=chosen))
        return Path(chosen)
    if install:  # no question from the one line: it says how to give Godot
        echo(t(Msg.SETUP_INSTALL_NO_GODOT))
        return None
    answer = clean(ask(t(Msg.SETUP_ASK_GODOT)))
    if not answer:
        echo(t(Msg.SETUP_NO_GODOT))
        return None
    return _given_godot(answer, echo)


def _given_godot(answer: str, echo: Callable[[str], None]) -> Path | None:
    """A Godot named by a person: its exe, or the folder it was unzipped to (its console build)."""
    path = Path(answer).expanduser()
    if path.is_dir():  # the folder Godot was unzipped to: its console build, as above
        inside = [str(p) for pattern in GODOT_GLOBS for p in sorted(path.glob(pattern))]
        picked = choose_godot(list(dict.fromkeys(inside)))
        if picked:
            echo(t(Msg.SETUP_GODOT_FOUND, path=picked))
            return Path(picked).resolve()
    if not path.is_file():
        echo(t(Msg.SETUP_GODOT_MISSING, path=str(path)))
        return None
    return path.resolve()


def _ask(question: str) -> str:
    try:
        return input(question + " ")
    except (EOFError, KeyboardInterrupt):  # no answer: the caller says why it stops
        typer.echo("")
        return ""


def setup_command(
    game: Annotated[str | None, typer.Argument(help=t(Msg.SETUP_OPT_GAME))] = None,
    godot: Annotated[str | None, typer.Option("--godot", help=t(Msg.SETUP_OPT_GODOT))] = None,
    install: Annotated[bool, typer.Option("--install", hidden=True)] = False,
) -> None:
    """``nightplay setup`` (registered in main.py)."""
    from adapters.host_system import SystemBackground
    from adapters.host_system.browser import SystemBrowser
    from adapters.host_system.godot_places import SystemGodotPlaces
    from adapters.ui_http import LocalServer
    from apps.cli.setup_note import note_of, remember
    from apps.cli.ui_cli import UiOptions, execute_ui

    said: list[str] = []

    def echo(line: str) -> None:
        said.append(line)
        typer.echo(line)

    def open_ui(project: Path) -> int:
        return execute_ui(UiOptions(project=project), server=LocalServer(),
                          browser=SystemBrowser(), background=SystemBackground(),
                          echo=typer.echo)  # fmt: skip

    code = execute_setup(game, ask=_ask, places=SystemGodotPlaces(), open_ui=open_ui, echo=echo,
                         record=lambda code, game: remember(code, said, note_of(game)),
                         godot=godot, install=install)  # fmt: skip
    raise typer.Exit(code)
