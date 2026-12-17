"""``nightplay godot install`` and ``nightplay godot check-export`` (ADR-0014)."""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from pathlib import Path

from adapters.clock_system import SystemClock
from adapters.device_godot import ExportFailedError, check_export, install_addon
from apps.cli.godot_project import GLUE_FOLDER, ProjectError, load_godot_project, project_folder
from apps.cli.run import ExitCode, new_run_folder
from core.i18n import Msg, t
from core.schema import DefinitionError

EXPORT_FOLDER = "export-check"


def _game_dir(project: Path, environ: Mapping[str, str]) -> tuple[Path, Path | None]:
    """The game folder, and the Godot executable when nightplay.yaml names one. Called at the top
    of the repository, the game in game/ is the one meant, as init finds it."""
    project = project_folder(project)
    if (project / "project.godot").is_file():
        return project, None
    loaded = load_godot_project(project, environ)
    return loaded.game, loaded.executable


def execute_install(
    project: Path, *, echo: Callable[[str], None], environ: Mapping[str, str] = os.environ
) -> int:
    try:
        game, _ = _game_dir(project, environ)
        report = install_addon(game)
    except (ProjectError, DefinitionError, FileNotFoundError) as error:
        echo(str(error))
        return ExitCode.DEFINITION
    echo(t(Msg.GODOT_INSTALLED, count=len(report.copied), path=str(game)))
    for change in report.changes:
        echo(f"  {change}")
    if not report.changes:
        echo(t(Msg.GODOT_INSTALL_UNCHANGED))
    return ExitCode.OK


def execute_check_export(
    project: Path,
    *,
    preset: str,
    out: Path | None,
    echo: Callable[[str], None],
    environ: Mapping[str, str] = os.environ,
) -> int:
    try:
        game, executable = _game_dir(project, environ)
    except (ProjectError, DefinitionError) as error:
        echo(str(error))
        return ExitCode.DEFINITION
    raw = environ.get("NIGHTPLAY_GODOT")
    executable = Path(raw) if raw else executable
    if executable is None or not executable.is_file():
        echo(t(Msg.VERIFY_NO_EXECUTABLE, env="NIGHTPLAY_GODOT"))
        return ExitCode.DEFINITION
    # Inside nightplay/ when there is one: its .gitignore keeps the build out of git.
    base = project / GLUE_FOLDER if (project / GLUE_FOLDER).is_dir() else project
    folder = new_run_folder(out or base / EXPORT_FOLDER, SystemClock())
    try:
        result = check_export(executable, game, folder, preset=preset)
    except ExportFailedError as error:
        echo(t(Msg.GODOT_CHECK_EXPORT_FAILED, detail=str(error)))
        return ExitCode.ENVIRONMENT
    for name in result.files_with_marker:
        echo(t(Msg.GODOT_CHECK_MARKER, file=name))
    for line in result.startup_errors[:5]:
        echo(t(Msg.GODOT_CHECK_ERROR, line=line))
    if result.port_open:
        echo(t(Msg.GODOT_CHECK_PORT))
    echo(t(Msg.GODOT_CHECK_OK if result.ok else Msg.GODOT_CHECK_NG, path=str(folder)))
    return ExitCode.OK if result.ok else ExitCode.FAILED
