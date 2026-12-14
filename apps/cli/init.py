"""``nightplay init``: NightPlay's settings for a game it has never seen (ADR-0051).

Writes the three lines of ``nightplay/nightplay.yaml`` beside project.godot (and where
Godot is, when it can be found), then says what NightPlay will press and whether the
game's history lets ``nightplay twin --base HEAD~1`` run. It changes none of the game's
own files: the add-on is copied into each checkout when twin runs (ADR-0026).
"""

from __future__ import annotations

import shutil
from collections.abc import Callable, Mapping
from pathlib import Path

from adapters.vcs_git import PrivateClone
from apps.cli.godot_project import (
    GLUE_FOLDER,
    GODOT_ENV,
    PROJECT_FILE,
    find_game,
    input_actions,
)
from apps.cli.run import ExitCode
from core.explore import BUILT_IN_ACTIONS
from core.i18n import Msg, t
from core.ports import WorkspaceError

GODOT_NAMES = ("godot", "godot4", "Godot")  # what Godot is often called on the PATH
IGNORED = "runs/\nrepro/\nfeedback/\nsetup-last.txt\n"  # what NightPlay writes beside its settings
TAPES_CONFIG = "geckotch.yaml"
# Plays recorded in any game (PM 11/27): the one start is the game's own (no checkpoint to
# jump to) and a print holds what every game has (np.* in the add-on's expressions.gd).
# A game with glue of its own writes its own geckotch.yaml instead (README, the last part).
DEFAULT_TAPES = """\
schema: geckotch/project@1
# Written by nightplay setup for any game (ADR-0093). A play starts as the game starts, and
# every 30 frames a print holds the current scene, the camera in use, how many nodes there
# are, which sounds were started and the screen in view. A game with checkpoints and states
# of its own may write its own file (see the README).
every: 30
watch:
  scene: np.scene_path()
  camera: np.camera()
  nodes: np.node_count()
  screen: np.screen()
  sounds: np.sounds()
starts:
  boot: ""
"""
SHOWN_ACTIONS = 8
NIGHTPLAY = Path(__file__).resolve().parents[2]  # where uv finds NightPlay's own project


def execute_init(
    project: Path,
    *,
    godot: Path | None,
    echo: Callable[[str], None],
    environ: Mapping[str, str],
    twin_hint: bool = True,
) -> int:
    """``twin_hint``: end with the ``nightplay twin`` line (setup leaves it out: its next step is
    the page's button, and two next steps left a tester unsure which to take, rc10 11/28)."""
    found = find_game(project)  # the one rule of setup, ui, twin and the MCP (PM 11/27)
    if found is None:
        echo(t(Msg.INIT_NO_PROJECT, path=str(project.resolve())))
        return ExitCode.DEFINITION
    project = found
    glue = project / GLUE_FOLDER
    config = glue / PROJECT_FILE
    executable = find_godot(godot, environ)
    if config.is_file():
        echo(t(Msg.INIT_KEPT, path=str(config)))
    else:
        glue.mkdir(exist_ok=True)
        config.write_text(_config_text(executable), encoding="utf-8")
        ignore = glue / ".gitignore"
        if not ignore.exists():
            ignore.write_text(IGNORED, encoding="utf-8")
        echo(t(Msg.INIT_WRITTEN, path=str(config)))
        if executable is None:
            echo(t(Msg.INIT_NO_GODOT, env=GODOT_ENV, path=str(config)))
    tapes_config = glue / TAPES_CONFIG
    if not tapes_config.exists():  # a game's own (glue) is kept
        tapes_config.write_text(DEFAULT_TAPES, encoding="utf-8")
    actions = input_actions((project / "project.godot").read_text(encoding="utf-8"))
    if actions:
        shown = ", ".join(actions[:SHOWN_ACTIONS])
        if len(actions) > SHOWN_ACTIONS:
            shown += t(Msg.INIT_MORE, count=len(actions) - SHOWN_ACTIONS)
        echo(t(Msg.INIT_ACTIONS, count=len(actions), actions=shown))
    else:
        echo(t(Msg.INIT_BUILT_IN, actions=", ".join(BUILT_IN_ACTIONS)))
    if (step := _next_step(project, twin_hint=twin_hint)) is not None:
        echo(step)
    return ExitCode.OK


def find_godot(given: Path | None, environ: Mapping[str, str]) -> Path | None:
    """Godot from the command line, NIGHTPLAY_GODOT, or the PATH; None when none is there."""
    if given is not None:
        return given.resolve()
    if raw := environ.get(GODOT_ENV):
        return Path(raw)
    for name in GODOT_NAMES:
        found = shutil.which(name, path=environ.get("PATH", ""))
        if found:
            return Path(found)
    return None


def _config_text(executable: Path | None) -> str:
    lines = ["schema: nightplay/project@1", "godot:"]
    if executable is not None:
        lines.append(f"  executable: {executable.as_posix()}")
    lines.append("  project: ..")
    return "\n".join(lines) + "\n"


def _next_step(project: Path, *, twin_hint: bool) -> str | None:
    try:
        top = PrivateClone.toplevel(project)
    except WorkspaceError:
        return t(Msg.INIT_NOT_GIT)
    try:
        PrivateClone(top, top).resolve("HEAD~1")
    except WorkspaceError:
        return t(Msg.INIT_ONE_COMMIT)
    if not twin_hint:
        return None
    command = f"uv run --no-dev --project {NIGHTPLAY} nightplay twin --base HEAD~1"
    return t(Msg.INIT_NEXT, path=str(project), command=command)
