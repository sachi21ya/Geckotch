"""``nightplay geckotch walk``: a recording that walks the game's menus by itself (PM 11/27).

The boot measure: a bot from the game's start left the first menu in neither public game, so
no replay reached the play. Here the game starts as it starts (no checkpoint), on a hidden
desktop, and a stepped recording runs: the frames are given ``STEP`` at a time, as a replay
gives them (a recording on the wall clock started up otherwise than its replay: 17 nodes
against 21 at frame 30, before any input, 11/27 04:31). Between the steps the buttons that
can be pressed now are read (the probe's ``ui.targets``) and one is pressed at the next frame
by the rules of core/explore/menu.py (``click:<name>``, recorded like any input); with no
button, ui_accept and ui_down in turn. It stops when the scene changes, when no button has
been there for a while and the scene's nodes changed (the play began), when only quitting is
left, or at the limit. The tape is kept only when it replays the same once; else it goes to
``tapes\\rejected``.
"""

from __future__ import annotations

import json
import os
import shutil
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Protocol

from adapters.device_godot import GodotConfig, GodotGame
from apps.cli.geckotch import _RUN_ERRORS, _load, execute_replay
from apps.cli.geckotch_play import TapeGamePort, open_play
from apps.cli.godot_import import Importer, import_if_new
from apps.cli.godot_project import RUNS_FOLDER, game_config
from apps.cli.run import ExitCode, new_run_folder
from core.explore.menu import Target, choose_target
from core.i18n import Msg, t
from core.model import FrameInput
from core.ports import ClockPort
from core.tape.model import TapeHead, head_line

TAPES = "tapes"
REJECTED = "rejected"
STEP = 30  # frames between two looks (half a second at 60 fps)
TAIL = 60  # frames run after the walk ends, so the last prints show where it got to
EMPTY_STEPS = 4  # no button for 2 s and the scene or its nodes changed: the play began
KEYS = ("ui_accept", "ui_down")  # with no button: "press any key", menus chosen by keys
NODES = ("walk_nodes", "np.node_count()")  # the current scene's nodes, read by the walk
# the screen in view (PM 11/27): a game that builds its screens in code keeps one scene path
SCREEN = ("walk_screen", "np.screen()")


class WalkGamePort(TapeGamePort, Protocol):
    def tape_record(
        self,
        path: str,
        paths: Sequence[str],
        every: int,
        frames: int,
        inputs: Sequence[FrameInput],
        stepped: bool = False,
    ) -> None: ...

    def scene(self) -> str: ...

    def ui_targets(self) -> list[Target]: ...


Replay = Callable[..., int]


def execute_walk(
    game_dir: Path,
    *,
    limit_s: float = 120.0,
    echo: Callable[[str], None],
    environ: Mapping[str, str] = os.environ,
    factory: Callable[[GodotConfig, ClockPort], WalkGamePort] | None = None,
    clock: ClockPort | None = None,
    desktop: str = "",
    importer: Importer | None = None,
    replay: Replay = execute_replay,
    then: Sequence[tuple[str, float]] = (),
) -> int:
    """``then``: actions held, one after the other, for so many seconds once the menus are
    behind (the scene changed or the play began): a walk into the play itself (PM 11/27,
    the steps of atobarai's 26fcf51 are heard only when the player walks)."""
    from adapters.clock_system import SystemClock

    clock = clock or SystemClock()
    loaded = _load(game_dir, environ, echo)
    if loaded is None:
        return ExitCode.DEFINITION
    project, config = loaded
    if not import_if_new(project, project.executable, clock=clock, echo=echo, importer=importer):
        return ExitCode.ENVIRONMENT
    stamp = clock.now().astimezone()
    tape = project.glue / TAPES / f"{stamp:%Y%m%d-%H%M%S}-boot-walk.jsonl"
    tape.parent.mkdir(parents=True, exist_ok=True)
    log_dir = new_run_folder(project.glue / RUNS_FOLDER / "geckotch", clock)
    settings = replace(game_config(project, log_dir), hidden_desktop=desktop)
    game: WalkGamePort = (factory or _real_walk)(settings, clock)
    fps = project.settings.fixed_fps
    limit = round(limit_s * fps)
    echo(t(Msg.WALK_START, limit=f"{limit_s:g}", path=str(tape)))
    try:
        watches = (*config.all_watches, NODES, SCREEN)  # the replay registers the same
        found = open_play(game, "", project.settings.seed, watches, config.settings_paths,
                          render=True)  # fmt: skip
        head = TapeHead(kind="bot", start="", seed=project.settings.seed, fps=fps,
                        every=config.every, paths=config.print_paths,
                        watches=watches, settings=found, game_commit=None,
                        created_at=stamp.isoformat(timespec="seconds"))  # fmt: skip
        tape.write_text(head_line(head), encoding="utf-8")
        held = [(action, round(seconds * fps)) for action, seconds in then]
        frames = limit + TAIL + STEP + sum(n for _, n in held)
        game.tape_record(str(tape), head.paths, head.every, frames, (), stepped=True)
        why, pressed, inputs, frame = _walk(game, limit_frames=limit)
        if why in ("scene", "no-buttons"):
            for action, n in held:
                pressed.append(action)
                inputs = [*inputs, FrameInput(frame + 1, action, True)]
                frame = game.advance(n, inputs).frame
                inputs = [FrameInput(frame + 1, action, False)]
        game.advance(TAIL, inputs)  # what the last look asked for, then a little more
        game.tape_finish()
    except _RUN_ERRORS as error:
        echo(t(Msg.GECKOTCH_FAILED, detail=str(error)))
        return ExitCode.ENVIRONMENT
    finally:
        game.close()
    echo(t(Msg.WALK_ENDED, why=t(WHY[why]), pressed=", ".join(pressed) or "-"))
    if why == "deaf":  # a tape where nothing happened checks nothing (gdb, gk-g3b 11/27)
        _set_aside(tape)
        echo(t(Msg.WALK_DEAF))
        return ExitCode.FAILED
    if why in ("only-quit", "limit") and not pressed:
        _set_aside(tape)
        return ExitCode.FAILED
    if replay(tape, echo=echo, project_dir=game_dir, repeat=1, desktop=desktop) != ExitCode.OK:
        _set_aside(tape)
        echo(t(Msg.WALK_UNSTEADY))
        return ExitCode.FAILED
    for made in tape.parent.glob(f"{tape.stem}.replay-*"):  # its check, not a tape
        made.unlink()
    echo(t(Msg.WALK_KEPT, path=str(tape)))
    return ExitCode.OK


def _real_walk(config: GodotConfig, clock: ClockPort) -> WalkGamePort:
    return GodotGame(config, clock)


WHY = {
    "scene": Msg.WALK_WHY_SCENE,
    "no-buttons": Msg.WALK_WHY_NO_BUTTONS,
    "only-quit": Msg.WALK_WHY_ONLY_QUIT,
    "limit": Msg.WALK_WHY_LIMIT,
    "deaf": Msg.WALK_WHY_DEAF,
}


def _walk(game: WalkGamePort, *, limit_frames: int) -> tuple[str, list[str], list[FrameInput], int]:
    """Why it stopped, what it pressed in order, the inputs still to give, and the frame.
    "deaf": at the limit with no button ever read and the scene's nodes as at the start, so
    the keys it pressed moved nothing (a menu of plain Controls, or keys of the game's own)."""
    first = game.scene()
    nodes = _nodes(game)
    buttons = False
    counts: Counter[str] = Counter()
    pressed: list[str] = []
    empty = 0
    held = ""  # the key pressed at the last look, let go at this one
    inputs: list[FrameInput] = []
    frame = 0
    while frame < limit_frames:
        frame = game.advance(STEP, inputs).frame
        inputs = []
        if held:
            inputs.append(FrameInput(frame + 1, held, False))
            held = ""
        if game.scene() != first:
            return "scene", pressed, inputs, frame
        targets: Sequence[Target] = game.ui_targets()
        if not targets:
            empty += 1
            # the play began only if something changed (the scene's nodes, or the screen in
            # view); else a title waits for a key or a menu is chosen by keys (PM 11/27):
            # ui_accept and ui_down in turn
            if empty >= EMPTY_STEPS and pressed and _nodes(game) != nodes:
                return "no-buttons", pressed, inputs, frame
            held = KEYS[(empty - 1) % len(KEYS)]
            pressed.append(held)
            inputs.append(FrameInput(frame + 1, held, True))
            continue
        empty = 0
        buttons = True
        name = choose_target(targets, counts)
        if name is None:
            return "only-quit", pressed, inputs, frame
        counts[name] += 1
        pressed.append(name)
        inputs.append(FrameInput(frame + 1, f"click:{name}", True))
    if not buttons and _nodes(game) == nodes:
        return "deaf", pressed, inputs, frame
    return "limit", pressed, inputs, frame


def _nodes(game: WalkGamePort) -> object:
    """The scene's nodes and the screen in view: either changing means the play began."""
    keys = [f"watch.{NODES[0]}", f"watch.{SCREEN[0]}"]
    state = game.read_state(keys)
    return tuple(json.dumps(state.get(key), sort_keys=True) for key in keys)


def _set_aside(tape: Path) -> None:
    folder = tape.parent / REJECTED
    folder.mkdir(exist_ok=True)
    for one in [tape, *tape.parent.glob(f"{tape.stem}.replay-*")]:
        shutil.move(str(one), str(folder / one.name))


def parse_then(given: Sequence[str]) -> list[tuple[str, float]] | None:
    """``action:seconds`` each (``move_forward:4``); None when one is not."""
    held = []
    for one in given:
        action, _, seconds = one.rpartition(":")
        try:
            value = float(seconds)
        except ValueError:
            return None
        if not action or value <= 0:
            return None
        held.append((action, value))
    return held
