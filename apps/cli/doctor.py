"""``nightplay doctor``: what is in the way on this PC (PM 11/27, ADR-0102).

Today's two stops on a trial game (where Godot is, a git folder another Windows user owns, where
setup kept its reason) were found by people reading logs. This looks at each thing a check
needs and says, a line each, what it found and how to put it right (core/doctor.py): uv and
Python, the game's folder, git (the game's and the check's own clone), Godot (where the
settings say, the console build, version 4), NightPlay's settings and the last setup, the
recorded plays, the room on the disk where the checks run, and a port for the page. Godot
is only asked for its version (it opens no game). Nothing is sent anywhere.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Callable, Mapping
from pathlib import Path

from apps.cli.godot_project import GLUE_FOLDER, ProjectError, find_game, load_godot_project
from apps.cli.setup_note import last_stop, note_of
from apps.cli.twin_quick import default_place
from apps.cli.unity_project import find_unity_project, meta_line, unity_lines
from apps.ui.tapes import TapeShelf
from core.doctor import (
    Line,
    exit_code,
    free_mark,
    godot_version_ok,
    is_dubious,
    python_ok,
    render,
    windows_libraries,
)
from core.i18n import Msg, t
from core.ports import DoctorPort
from core.schema import DefinitionError
from core.tape.config import TapeConfigError, load_tape_config

TAPES_CONFIG = "geckotch.yaml"
RESULTS = "twin"  # the check's tables, beside its clone (ui_cli.RESULTS)


def execute_doctor(
    start: Path,
    *,
    port: DoctorPort,
    environ: Mapping[str, str] = os.environ,
    echo: Callable[[str], None],
    home: str | None = None,
) -> int:
    lines: list[Line] = []
    lines.append(_uv(port))
    version = sys.version_info[:2]
    lines.append(Line("ok" if python_ok(version) else "bad", "Python",
                      ".".join(map(str, version)), t(Msg.DOCTOR_PYTHON_FIX)))  # fmt: skip
    game = find_game(start)
    unity = find_unity_project(start) if game is None else None
    if unity is not None:  # a Unity game (ADR-0161): its Editor, not Godot
        game = unity
        lines.append(Line("ok", t(Msg.DOCTOR_GAME), str(game)))
        lines.extend(_git(port, game, environ))
        meta = meta_line(port.run, game)
        lines.extend([meta] if meta is not None else [])
        lines.extend(unity_lines(game, environ))
    elif game is None:
        lines.append(Line("bad", t(Msg.DOCTOR_GAME), t(Msg.DOCTOR_NO_GAME, path=str(start)),
                          t(Msg.DOCTOR_NO_GAME_FIX)))  # fmt: skip
    else:
        lines.append(Line("ok", t(Msg.DOCTOR_GAME), str(game)))
        lines.extend(_extensions(game))
        lines.extend(_git(port, game, environ))
        lines.extend(_settings(port, game, environ))
    lines.append(_room(port, game, environ))
    lines.append(Line("ok", t(Msg.DOCTOR_PORT), t(Msg.DOCTOR_PORT_OK)) if port.can_listen()
                 else Line("bad", t(Msg.DOCTOR_PORT), t(Msg.DOCTOR_PORT_NO),
                           t(Msg.DOCTOR_PORT_FIX)))  # fmt: skip
    for text in render(lines, home=home if home is not None else str(Path.home())):
        echo(text)
    return exit_code(lines)


def _uv(port: DoctorPort) -> Line:
    code, said = port.run(["uv", "--version"])
    if code == 0:
        return Line("ok", "uv", said.strip().splitlines()[0] if said.strip() else "uv")
    return Line("bad", "uv", t(Msg.DOCTOR_UV_NO), t(Msg.DOCTOR_UV_FIX))


def _git(port: DoctorPort, game: Path, environ: Mapping[str, str]) -> list[Line]:
    code, said = port.run(["git", "-C", str(game), "rev-parse", "--show-toplevel"])
    if is_dubious(said):
        top = game
        line = Line("warn", "git", t(Msg.DOCTOR_GIT_OWNER, path=str(game)),
                    t(Msg.DOCTOR_GIT_OWNER_FIX, path=game.as_posix()))  # fmt: skip
    elif code != 0:
        return [Line("bad", "git", t(Msg.DOCTOR_GIT_NO, path=str(game)), t(Msg.DOCTOR_GIT_NO_FIX))]
    else:
        top = Path(said.strip().splitlines()[-1]) if said.strip() else game
        line = Line("ok", "git", str(top))
    clone = default_place(top, environ) / "repo"
    if not clone.is_dir():
        return [line, Line("ok", t(Msg.DOCTOR_CLONE), t(Msg.DOCTOR_CLONE_NONE))]
    code, said = port.run(["git", "-C", str(clone), "rev-parse", "--show-toplevel"])
    if is_dubious(said):
        return [line, Line("warn", t(Msg.DOCTOR_CLONE), t(Msg.DOCTOR_GIT_OWNER, path=str(clone)),
                           t(Msg.DOCTOR_CLONE_OWNER_FIX))]  # fmt: skip
    if code != 0:
        return [line, Line("warn", t(Msg.DOCTOR_CLONE), t(Msg.DOCTOR_CLONE_BROKEN, path=str(clone)),
                           t(Msg.DOCTOR_CLONE_BROKEN_FIX, path=str(clone)))]  # fmt: skip
    return [line, Line("ok", t(Msg.DOCTOR_CLONE), str(clone))]


def _settings(port: DoctorPort, game: Path, environ: Mapping[str, str]) -> list[Line]:
    lines: list[Line] = []
    stopped = last_stop(note_of(game))
    if stopped is not None:
        lines.append(Line("warn", "setup", t(Msg.DOCTOR_SETUP_STOPPED, reason=stopped),
                          t(Msg.DOCTOR_SETUP_FIX)))  # fmt: skip
    try:
        project = load_godot_project(game, environ)
    except (ProjectError, DefinitionError) as error:
        said = str(error).splitlines()[0]
        if "Godot" in said:  # the settings stopped at the executable: Godot's own fix
            lines.append(Line("bad", "Godot", said, t(Msg.DOCTOR_GODOT_FIX)))
        else:
            lines.append(Line("bad", t(Msg.DOCTOR_SETTINGS), said, t(Msg.DOCTOR_SETUP_FIX)))
        return lines
    lines.append(_godot(port, project.executable))
    tapes = game / GLUE_FOLDER / TAPES_CONFIG
    try:
        load_tape_config(tapes.read_text(encoding="utf-8"), str(tapes))
        lines.append(Line("ok", t(Msg.DOCTOR_SETTINGS), str(game / GLUE_FOLDER)))
    except OSError:
        lines.append(Line("warn", t(Msg.DOCTOR_SETTINGS), t(Msg.DOCTOR_NO_TAPES_CONFIG),
                          t(Msg.DOCTOR_SETUP_FIX)))  # fmt: skip
    except TapeConfigError as error:
        lines.append(Line("bad", t(Msg.DOCTOR_SETTINGS), str(error).splitlines()[0],
                          t(Msg.DOCTOR_TAPES_CONFIG_FIX, path=str(tapes))))  # fmt: skip
    results = default_place(_top(game), environ) / RESULTS
    listed = TapeShelf(game, results).listing()
    rows = listed["tapes"]
    assert isinstance(rows, list)
    again = sum(1 for row in rows if row.get("replay") == "rerecord")
    if not rows:
        lines.append(Line("warn", t(Msg.DOCTOR_TAPES), t(Msg.DOCTOR_TAPES_NONE),
                          t(Msg.DOCTOR_TAPES_NONE_FIX)))  # fmt: skip
    elif again:
        lines.append(Line("warn", t(Msg.DOCTOR_TAPES), t(Msg.DOCTOR_TAPES_COUNT, count=len(rows),
                          again=again), t(Msg.DOCTOR_TAPES_AGAIN_FIX)))  # fmt: skip
    else:
        lines.append(Line("ok", t(Msg.DOCTOR_TAPES), t(Msg.DOCTOR_TAPES_COUNT, count=len(rows),
                                                       again=0)))  # fmt: skip
    return lines


def _extensions(game: Path) -> list[Line]:
    """GDExtensions whose Windows library is not there: the game's scenes would not load, so
    every recording and check runs on nothing (reia, gk-g3b 11/27). No line for a game
    without any."""
    found = sorted(p for p in game.rglob("*.gdextension") if ".godot" not in p.parts)
    if not found:
        return []
    lines: list[Line] = []
    for file in found:
        name = file.relative_to(game).as_posix()
        try:
            named = windows_libraries(file.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
        if not named:
            lines.append(Line("bad", "GDExtension", t(Msg.DOCTOR_GDEXT_NO_WINDOWS, file=name),
                              t(Msg.DOCTOR_GDEXT_FIX)))  # fmt: skip
        elif not any(_library(game, file, path).is_file() for path in named):
            lines.append(Line("bad", "GDExtension", t(Msg.DOCTOR_GDEXT_MISSING, file=name,
                              path=named[0]), t(Msg.DOCTOR_GDEXT_FIX)))  # fmt: skip
    if not lines:
        lines.append(Line("ok", "GDExtension", t(Msg.DOCTOR_GDEXT_OK, count=len(found))))
    return lines


def _library(game: Path, file: Path, path: str) -> Path:
    """res:// is the game's folder; any other path is beside the .gdextension."""
    if path.startswith("res://"):
        return game / path.removeprefix("res://")
    return file.parent / path


def _godot(port: DoctorPort, executable: Path) -> Line:
    if not executable.is_file():
        return Line("bad", "Godot", t(Msg.DOCTOR_GODOT_MISSING, path=str(executable)),
                    t(Msg.DOCTOR_GODOT_FIX))  # fmt: skip
    code, said = port.run([str(executable), "--headless", "--version"])
    version = said.strip().splitlines()[-1] if said.strip() else ""
    if code != 0 or not godot_version_ok(version):
        return Line("bad", "Godot", t(Msg.DOCTOR_GODOT_VERSION, path=str(executable),
                                      version=version or "-"), t(Msg.DOCTOR_GODOT_FIX))  # fmt: skip
    if "console" not in executable.name.lower():
        seen = t(Msg.DOCTOR_GODOT_SEEN, path=str(executable), version=version)
        return Line("warn", "Godot", seen, t(Msg.DOCTOR_GODOT_CONSOLE_FIX))
    return Line("ok", "Godot", t(Msg.DOCTOR_GODOT_SEEN, path=str(executable), version=version))


def _room(port: DoctorPort, game: Path | None, environ: Mapping[str, str]) -> Line:
    place = default_place(_top(game), environ) if game is not None else Path.home()
    free = port.free_bytes(place)
    gib = f"{free / 1024**3:.0f} GB"
    return Line(free_mark(free), t(Msg.DOCTOR_ROOM), t(Msg.DOCTOR_ROOM_SEEN, free=gib),
                t(Msg.DOCTOR_ROOM_FIX))  # fmt: skip


def _top(game: Path | None) -> Path:
    from adapters.vcs_git import PrivateClone
    from core.ports import WorkspaceError

    assert game is not None
    try:
        return PrivateClone.toplevel(game)
    except WorkspaceError:
        return game


__all__ = ["execute_doctor"]
