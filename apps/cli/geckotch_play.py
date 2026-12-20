"""Record a play to a tape and replay it (ADR-0064), on any game that speaks the probe.

Recording and replaying open the game the same way: start it, register the print's
expressions (np.watch), jump to the start's checkpoint with the seed, read the settings.
"""

from __future__ import annotations

import contextlib
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Literal, Protocol

from core.model import Advanced, FrameInput, GameLaunch, JsonValue, ProbeInfo
from core.ports import GameStoppedError, RunEnvironmentError
from core.tape.config import TapeConfig
from core.tape.model import Tape, TapeHead, head_line, parse_tape
from core.tape.played import idle_frames

JUMP_COMMAND = "checkpoint.jump"
WATCH_COMMAND = "np.watch"
RUN_ID = "geckotch"


class TapeRunError(Exception):
    """A recording or replay could not be made; the message says why (English, for logs)."""


class SettingsChangedError(TapeRunError):
    """The game's settings differ from the recording's: the replay would not be the same."""


class WindowChangedError(TapeRunError):
    """The drawn game window differs from the recording's (size or stretch scale)."""


class TapeGamePort(Protocol):
    def launch(self, launch: GameLaunch) -> ProbeInfo: ...

    def run_command(self, name: str, args: Mapping[str, JsonValue]) -> JsonValue: ...

    def read_state(self, paths: Sequence[str]) -> dict[str, JsonValue]: ...

    def advance(self, frames: int, inputs: Sequence[FrameInput]) -> Advanced: ...

    def tape_record(
        self,
        path: str,
        paths: Sequence[str],
        every: int,
        frames: int,
        inputs: Sequence[FrameInput],
    ) -> None: ...

    def wait_exit(self, limit_s: float) -> bool: ...

    def tape_play(
        self, path: str, out: str, paths: Sequence[str], every: int, telemetry: str = ""
    ) -> None: ...

    def tape_finish(self) -> None: ...

    def save_state(self, path: str) -> str: ...

    def load_state(self, path: str) -> str: ...

    def close(self) -> None: ...


def record_tape(
    game: TapeGamePort,
    config: TapeConfig,
    start_name: str,
    path: Path,
    *,
    seed: int,
    kind: Literal["person", "bot"],
    frames: int,
    inputs: Sequence[FrameInput],
    created_at: str,
    game_commit: str | None,
    limit_s: float,
    fps: int,
    idle_s: float = 0.0,
) -> None:
    """Open the game drawn, write the head, and record until the game ends.

    ``frames`` 0: until the person closes the window (or ``limit_s`` runs out: then
    RecordStoppedError). ``idle_s``: also stop once nothing has been pressed for so long
    (a window left open, a trial game 11/27), looked at every ``IDLE_LOOK_S``.
    """
    start = config.starts.get(start_name)
    if start is None:
        raise TapeRunError(
            f"no start named {start_name}; geckotch.yaml has {sorted(config.starts)}"
        )
    try:
        settings = open_play(
            game, start, seed, config.all_watches, config.settings_paths, render=True
        )
        head = TapeHead(
            kind=kind,
            start=start,
            seed=seed,
            fps=fps,
            every=config.every,
            paths=config.print_paths,
            watches=config.all_watches,
            settings=settings,
            game_commit=game_commit,
            created_at=created_at,
        )
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(head_line(head), encoding="utf-8")
        game.tape_record(str(path), head.paths, head.every, frames, inputs)
        _wait(game, path, limit_s=limit_s, idle_s=idle_s, fps=fps)
    finally:
        with contextlib.suppress(RunEnvironmentError, GameStoppedError):
            game.close()


IDLE_LOOK_S = 15.0  # how often a person's recording is looked at for presses


class RecordStoppedError(TapeRunError):
    """The recording was stopped: nothing pressed for the idle time, or the limit."""

    def __init__(self, waited_s: float, *, idle: bool) -> None:
        self.idle = idle
        why = "nothing was pressed for" if idle else "the recording still ran after"
        super().__init__(f"{why} {waited_s:g} s; stopped it")


def _wait(game: TapeGamePort, path: Path, *, limit_s: float, idle_s: float, fps: int) -> None:
    if idle_s <= 0:
        if not game.wait_exit(limit_s):
            raise RecordStoppedError(limit_s, idle=False)
        return
    waited = 0.0
    while waited < limit_s:
        step = min(IDLE_LOOK_S, limit_s - waited)
        if game.wait_exit(step):  # a condition wait: the game's end, at most `step`
            return
        waited += step
        idle = idle_frames(path.read_text(encoding="utf-8", errors="replace"), fps)
        if idle >= idle_s * fps:
            raise RecordStoppedError(idle_s, idle=True)
    raise RecordStoppedError(limit_s, idle=False)


def replay_tape(
    game: TapeGamePort,
    original: Tape,
    tape_path: Path,
    out: Path,
    *,
    render: bool,
    chunk: int,
) -> Tape:
    """Play ``original`` again from its start; the replay's own tape goes to ``out``."""
    end = original.end
    if end is None:
        raise TapeRunError("the tape has no end line: the recording did not finish")
    try:
        begin_replay(game, original, tape_path, out, render=render)
        play_to(game, end.frames, chunk)
        game.tape_finish()
    finally:
        with contextlib.suppress(RunEnvironmentError, GameStoppedError):
            game.close()
    return parse_tape(out.read_text(encoding="utf-8"))


def begin_replay(
    game: TapeGamePort, original: Tape, tape_path: Path, out: Path, *, render: bool
) -> None:
    """Open the game as the recording did and start playing ``original``; its own tape
    goes to ``out``. The game is left open."""
    head = original.head
    settings = open_play(
        game, head.start, head.seed, head.watches, tuple(head.settings), render=render
    )
    if dict(settings) != dict(head.settings):
        raise SettingsChangedError(f"settings now {settings}, recorded {dict(head.settings)}")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(head_line(head), encoding="utf-8")
    game.tape_play(str(tape_path), str(out), head.paths, head.every, str(telemetry_of(out)))
    # The game wrote its window into `out` before answering. Mouse motion reaches the
    # game scaled by the window's stretch, so a drawn replay in another size would turn
    # the view by another amount (G1-0 (b)). Headless has no window to compare.
    if render and original.window is not None:
        now = parse_tape(out.read_text(encoding="utf-8")).window
        if now is None or not now.same_as(original.window):
            raise WindowChangedError(f"window now {now}, recorded {original.window}")


def play_to(game: TapeGamePort, last: int, chunk: int, frame: int = 0) -> int:
    """Advance the game from ``frame`` to ``last``, ``chunk`` frames at a time."""
    while frame < last:
        frame = game.advance(min(chunk, last - frame), ()).frame
    return frame


def open_play(
    game: TapeGamePort,
    start: str,
    seed: int,
    watches: Sequence[tuple[str, str]],
    settings_paths: Sequence[str],
    *,
    render: bool,
) -> dict[str, JsonValue]:
    game.launch(GameLaunch(seed=seed, render=render, run_id=RUN_ID))
    for name, expr in watches:
        result = game.run_command(WATCH_COMMAND, {"name": name, "expr": expr})
        if isinstance(result, str) and result.startswith("error"):
            raise TapeRunError(f"np.watch {name}: {result}")
    if start:  # "": the game's own start, nothing to jump to (any game, PM 11/27)
        result = game.run_command(JUMP_COMMAND, {"id": start, "seed": seed})
        if isinstance(result, str) and result.startswith("error"):
            raise TapeRunError(f"{JUMP_COMMAND} {start}: {result}")
    return game.read_state(settings_paths) if settings_paths else {}


def telemetry_of(out: Path) -> Path:
    """Where a replay's frames go (ADR-0099): beside its tape, ``<out>.tm.jsonl``."""
    return out.with_name(out.stem + ".tm.jsonl")
