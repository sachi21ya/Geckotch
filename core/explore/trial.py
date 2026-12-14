"""Run one explore trial on a frame-stepped game, with the same watchers as verify."""

from __future__ import annotations

import contextlib

from core.explore.model import Signature, Trial, TrialResult, to_inputs
from core.model import FrameInput, GameLaunch
from core.ports import (
    ClockPort,
    GameStoppedError,
    ProbeCommandError,
    RunEnvironmentError,
    SteppedGamePort,
)
from core.scenario.model import Finding, Watcher
from core.scenario.watch import findings_from_events, findings_from_logs

JUMP_COMMAND = "checkpoint.jump"


def run_trial(
    game: SteppedGamePort,
    trial: Trial,
    clock: ClockPort,
    *,
    chunk_frames: int,
    log_ignore: tuple[str, ...] = (),
    run_id: str = "explore",
    log_dir: str = "",
    ignore: frozenset[Signature] = frozenset(),
    stop: bool = True,
    menu_every: int = 0,
    menu_until: int = 0,
) -> TrialResult:
    """Play ``trial``; by default it ends at the chunk that saw the first finding.

    ``ignore``: findings the game shows as it starts, whatever is pressed (ADR-0043). They
    neither stop the run nor count. ``stop=False`` plays every frame and keeps everything.
    ``menu_every``: a run from the game's boot that is still in the scene it booted into
    presses the scene's buttons, one every ``menu_every`` frames until frame
    ``menu_until`` (ADR-0045). The buttons are taken by their place in the list of the
    scene's targets, never by their text; run ``i`` begins with the ``i``-th.
    """
    t0 = clock.monotonic()
    findings: list[Finding] = []
    frame = 0
    scene: str | None = None

    def result(environment: str | None = None) -> TrialResult:
        return TrialResult(
            trial, tuple(findings), frame, clock.monotonic() - t0, environment, log_dir
        )

    try:
        game.launch(GameLaunch(seed=trial.start.seed, run_id=run_id))
        start = trial.start
        if start.checkpoint is not None:
            game.load_state(start.checkpoint)
        elif start.at is not None:
            game.run_command(JUMP_COMMAND, {"id": start.at, "seed": start.seed})
        for name, args in start.commands:
            game.run_command(name, args)
        pending = to_inputs(trial.moves)
        menu = MenuPresser(trial, menu_every, menu_until)
        while frame < trial.frames and not (stop and findings):
            if (press := menu.press(frame, scene)) is not None:
                pending = sorted([*pending, press], key=lambda event: (event.frame, event.pressed))
            chunk = min(chunk_frames, trial.frames - frame)
            due = [event for event in pending if event.frame < frame + chunk]
            pending = pending[len(due) :]
            advanced = game.advance(chunk, due)
            frame, scene = advanced.frame, advanced.scene
            seen = [
                *findings_from_events(advanced.events, None),
                *findings_from_logs(
                    game.read_logs(), log_ignore, frame=frame, scene=scene, step_id=None
                ),
            ]
            findings += [f for f in seen if Signature.of(f) not in ignore]
    except (RunEnvironmentError, ProbeCommandError) as error:
        return result(str(error))
    except GameStoppedError as error:
        watcher = Watcher.CRASH if error.exited else Watcher.STALL
        name = "exited" if error.exited else "no_response"
        findings.append(Finding(watcher, name, str(error), frame, scene))
        with contextlib.suppress(RunEnvironmentError, GameStoppedError):
            findings += findings_from_logs(
                game.read_logs(), log_ignore, frame=frame, scene=scene, step_id=None
            )
    finally:
        with contextlib.suppress(RunEnvironmentError, GameStoppedError):
            game.close()
    return result()


class MenuPresser:
    """The buttons a run presses while it stays in the scene it booted into (ADR-0045)."""

    def __init__(self, trial: Trial, every: int, until: int) -> None:
        start = trial.start
        self._on = every > 0 and start.checkpoint is None and start.at is None
        self._every = every
        self._until = until
        self._next = trial.index  # run i begins with the i-th button
        self._last = 0
        self._boot: str | None = None

    def press(self, frame: int, scene: str | None) -> FrameInput | None:
        if not self._on or scene is None:
            return None
        if self._boot is None:
            self._boot = scene
        if scene != self._boot or frame >= self._until:
            self._on = scene == self._boot  # once out of the boot scene, never again
            return None
        if frame - self._last < self._every:
            return None
        self._last = frame
        self._next += 1
        return FrameInput(frame, f"click:#{self._next - 1}", True)
