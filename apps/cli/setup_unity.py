"""``nightplay setup`` on a Unity game (ADR-0161 addendum 4): install.ps1's one line given a
folder with ProjectSettings/ProjectVersion.txt and no project.godot.

It writes nightplay/nightplay.yaml with ``engine: unity`` (a file already there is kept, as
init keeps one) and its .gitignore, then says whether Unity Hub has the Editor of the project's
version, in doctor's lines. A missing Editor stops it (exit 2) with nothing written: D could
not run. Unity itself
is never started, and its licence is not checked (only Unity can).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path

from apps.cli.godot_project import GLUE_FOLDER, PROJECT_FILE
from apps.cli.init import IGNORED
from apps.cli.run import ExitCode
from apps.cli.unity_project import find_unity_project, unity_lines
from core.doctor import exit_code, render
from core.i18n import Msg, t

UNITY_CONFIG = "schema: nightplay/project@1\nengine: unity\n"


def unity_game(given: Path) -> Path | None:
    """The Unity project of ``given`` when it is no Godot game's (setup's rule for Godot first)."""
    return find_unity_project(given)


def setup_unity(
    project: Path, *, echo: Callable[[str], None], environ: Mapping[str, str], home: str
) -> int:
    lines = unity_lines(project, environ)
    if exit_code(lines):  # no Editor for D: nothing written, as setup with no Godot
        for text in render(lines, home=home):
            echo(text)
        return ExitCode.DEFINITION
    glue = project / GLUE_FOLDER
    config = glue / PROJECT_FILE
    if config.is_file():
        echo(t(Msg.INIT_KEPT, path=str(config)))
    else:
        glue.mkdir(exist_ok=True)
        config.write_text(UNITY_CONFIG, encoding="utf-8", newline="\n")
        ignore = glue / ".gitignore"
        if not ignore.exists():
            ignore.write_text(IGNORED, encoding="utf-8")
        echo(t(Msg.INIT_WRITTEN, path=str(config)))
    for text in render(lines, home=home):
        echo(text)
    return ExitCode.OK


__all__ = ["UNITY_CONFIG", "setup_unity", "unity_game"]
