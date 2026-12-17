"""Find a Godot game's NightPlay folder: nightplay.yaml, scenarios and glue (ADR-0015)."""

from __future__ import annotations

import os
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from adapters.device_godot import GodotConfig, import_resources, seed_import_cache, sync_addon
from adapters.vcs_git import put_back
from core.explore import BUILT_IN_ACTIONS
from core.i18n import Msg, t
from core.model import Workspace
from core.schema import (
    GodotSettings,
    ScenarioDefinition,
    load_project_config,
    load_scenario_definition,
)

GLUE_FOLDER = "nightplay"
RUNS_FOLDER = "runs"
RENDER_USER_DIR = "appdata-render"  # user:// of drawn runs, kept for the shader cache
PROJECT_FILE = "nightplay.yaml"
PROJECT_SETTINGS = "project.godot"  # the game's own settings, as each commit has them
SCENARIOS_FOLDER = "scenarios"
SETUPS_FOLDER = "setups"  # scenarios that only build checkpoints; verify does not run them
GODOT_ENV = "NIGHTPLAY_GODOT"
_SECTION = re.compile(r"^\[(?P<name>[^\]]+)\]\s*$")
_ACTION = re.compile(r'^(?P<quote>"?)(?P<name>[^"=\s]+)(?P=quote)=\{')
_IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")  # as core.schema.fields


def find_game(start: Path) -> Path | None:
    """The folder of project.godot for ``start``: itself, its one subfolder with one, or the
    nearest folder above with one. setup, init, ui, twin and the MCP all use this one rule,
    so the settings are written and looked for in the same place (PM 11/27). Two or more
    below: None, which one is the person's to say."""
    start = start.resolve()
    if (start / PROJECT_SETTINGS).is_file():
        return start
    below = sorted(p.parent for p in start.glob(f"*/{PROJECT_SETTINGS}") if p.is_file())
    if below:
        return below[0] if len(below) == 1 else None
    return next((p for p in start.parents if (p / PROJECT_SETTINGS).is_file()), None)


def project_folder(given: Path) -> Path:
    """The folder whose nightplay/ holds the settings, for diff and godot install:
    the given one when it has nightplay/nightplay.yaml (also the layout with ``project: ../game``
    in it), else the game find_game finds, else the given one, told as before."""
    given = given.resolve()
    if (given / GLUE_FOLDER / PROJECT_FILE).is_file():
        return given
    return find_game(given) or given


def settings_file(game: Path) -> Path:
    """Where NightPlay's settings for this game are (nightplay\\nightplay.yaml beside it)."""
    return game / GLUE_FOLDER / PROJECT_FILE


class ProjectError(Exception):
    """The folder is not a NightPlay Godot project; the message is Japanese."""


@dataclass(frozen=True)
class GodotProject:
    glue: Path  # <project>/nightplay
    game: Path  # the folder of project.godot
    executable: Path
    settings: GodotSettings
    log_ignore: tuple[str, ...]
    scenarios: tuple[tuple[ScenarioDefinition, Path], ...]
    setups: tuple[tuple[ScenarioDefinition, Path], ...] = ()


def load_godot_project(project: Path, environ: Mapping[str, str] = os.environ) -> GodotProject:
    """Raises ProjectError, or DefinitionError for a broken YAML file."""
    glue = project / GLUE_FOLDER
    config_file = glue / PROJECT_FILE
    if not config_file.is_file():
        raise ProjectError(t(Msg.VERIFY_NO_GLUE, path=str(config_file)))
    config = load_project_config(config_file.read_text(encoding="utf-8"), str(config_file))
    if config.godot is None:
        raise ProjectError(t(Msg.VERIFY_NO_GODOT_SECTION, path=str(config_file)))
    settings = config.godot
    game = (glue / settings.project).resolve()
    if not (game / "project.godot").is_file():
        raise ProjectError(t(Msg.GODOT_NO_PROJECT, path=str(game)))
    if not settings.explore.actions:
        # Every action the game defines (ADR-0023): no choice made for the game.
        actions = input_actions((game / "project.godot").read_text(encoding="utf-8"))
        # None at all: Godot's built-in ui_* actions and the common keys (ADR-0044).
        actions = actions or list(BUILT_IN_ACTIONS)
        explore = settings.explore.model_copy(update={"actions": actions})
        settings = settings.model_copy(update={"explore": explore})
    raw = environ.get(GODOT_ENV) or settings.executable
    if not raw:
        raise ProjectError(t(Msg.VERIFY_NO_EXECUTABLE, env=GODOT_ENV))
    executable = Path(raw)
    if not executable.is_file():
        raise ProjectError(t(Msg.VERIFY_EXECUTABLE_MISSING, path=str(executable), env=GODOT_ENV))
    scenarios = _scenarios(glue / SCENARIOS_FOLDER)
    return GodotProject(
        glue=glue.resolve(),
        game=game,
        executable=executable,
        settings=settings,
        log_ignore=tuple(config.log.ignore),
        scenarios=scenarios,
        setups=_scenarios(glue / SETUPS_FOLDER),
    )


def godot_preparer(
    repository: Path, on_retry: Callable[[Path], None] | None = None
) -> Callable[[Workspace, GodotProject, Path], None]:
    """Bring a fresh checkout to where its game starts, for eval and twin alike.

    The import cache is copied from the game's own checkout, then the checkout is
    imported. ``on_retry`` is told of each import log set aside before the import was
    run again (ADR-0041).
    """

    def prepare(workspace: Workspace, project: GodotProject, log_dir: Path) -> None:
        sync_addon(project.game)  # the repository may have an older addon (ADR-0026)
        source = repository / project.game.resolve().relative_to(workspace.path.resolve())
        seed_import_cache(project.game, source)
        try:
            import_resources(
                project.executable,
                project.game,
                log_dir / "import.log",
                user_dir=log_dir / "appdata",
                on_retry=on_retry,
            )
        finally:
            # An editor plugin may have written into it while importing, and a crashed
            # import leaves that in: each version runs with its commit's (ADR-0070).
            put_back(workspace.path, workspace.commit, project.game / PROJECT_SETTINGS)

    return prepare


def input_actions(project_godot: str) -> list[str]:
    """The actions in the [input] section of a project.godot, in the order written.

    A name NightPlay cannot write in a repro (one with a space or a dot) is left out.
    """
    actions: list[str] = []
    section = ""
    for line in project_godot.splitlines():
        header = _SECTION.match(line)
        if header is not None:
            section = header["name"]
            continue
        found = _ACTION.match(line) if section == "input" else None
        if found is not None and _IDENTIFIER.fullmatch(found["name"]):
            actions.append(found["name"])
    return actions


def load_scenarios(folder: Path) -> tuple[tuple[ScenarioDefinition, Path], ...]:
    """The scenarios of a folder, by file name. Raises DefinitionError for a broken one."""
    return _scenarios(folder)


def _scenarios(folder: Path) -> tuple[tuple[ScenarioDefinition, Path], ...]:
    return tuple(
        (load_scenario_definition(path.read_text(encoding="utf-8"), str(path)), path)
        for path in sorted(folder.glob("*.yaml"))
    )


def game_config(project: GodotProject, log_dir: Path) -> GodotConfig:
    """How to start this project's game for one run, its evidence going to ``log_dir``."""
    settings = project.settings
    return GodotConfig(
        executable=project.executable,
        project=project.game,
        glue=project.glue,
        log_dir=log_dir,
        fixed_fps=settings.fixed_fps,
        response_timeout_s=settings.response_timeout_s,
        command_timeout_s=settings.command_timeout_s,
        stall_s=settings.stall_s,
        dark_below=settings.screen.dark_below,
        flat_below=settings.screen.flat_below,
        render_user_dir=project.glue / RUNS_FOLDER / RENDER_USER_DIR,
        audio=settings.audio,
    )
