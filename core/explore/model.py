"""Explore runs: random moves from a start state, and what they found (ADR-0018)."""

from __future__ import annotations

import random
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from core.model import FrameInput, JsonValue
from core.scenario.model import Finding, Watcher
from core.schema.godot import ExploreSettings

CLICK = "<click>"
LOOK = "<look>"
KEY = "key:"  # a key pressed as it is, by its name (Godot's OS.find_keycode_from_string)
# What explore presses in a game whose project.godot defines no input action (ADR-0044):
# Godot's built-in ui_* actions, and the keys games most often read directly. Not Escape:
# it often opens a menu that leaves the game, or quits it.
BUILT_IN_ACTIONS = (
    "ui_accept",
    "ui_cancel",
    "ui_up",
    "ui_down",
    "ui_left",
    "ui_right",
    f"{KEY}Up",
    f"{KEY}Down",
    f"{KEY}Left",
    f"{KEY}Right",
    f"{KEY}W",
    f"{KEY}A",
    f"{KEY}S",
    f"{KEY}D",
    f"{KEY}Space",
    f"{KEY}Enter",
)


@dataclass(frozen=True, order=True)
class Move:
    """Hold ``action`` for ``length`` frames from ``frame`` (counted from the start)."""

    frame: int
    action: str
    length: int


@dataclass(frozen=True)
class Start:
    name: str
    seed: int  # the game's seed for the run
    checkpoint: str | None = None  # a checkpoint file to load
    at: str | None = None  # the game's own checkpoint id
    commands: tuple[tuple[str, Mapping[str, JsonValue]], ...] = ()


@dataclass(frozen=True)
class Trial:
    index: int
    start: Start
    moves: tuple[Move, ...]
    frames: int


@dataclass(frozen=True)
class Signature:
    """What counts as "the same failure" when shrinking: same watcher, rule and scene."""

    watcher: Watcher
    name: str
    scene: str | None

    @staticmethod
    def of(finding: Finding) -> Signature:
        return Signature(finding.watcher, finding.name, finding.scene)


@dataclass(frozen=True)
class TrialResult:
    trial: Trial
    findings: tuple[Finding, ...]
    frames_run: int
    duration_s: float
    environment: str | None = None  # the game could not start; nothing was tested
    log_dir: str = ""

    @property
    def signature(self) -> Signature | None:
        return Signature.of(self.findings[0]) if self.findings else None


@dataclass(frozen=True)
class StartChoice:
    """A configured start, before a run picks its seed."""

    name: str
    checkpoint: str | None
    at: str | None
    vary_seed: bool
    commands: tuple[tuple[str, Mapping[str, JsonValue]], ...] = field(default_factory=tuple)


def plan_trial(
    master_seed: int,
    index: int,
    settings: ExploreSettings,
    starts: Sequence[StartChoice],
    default_seed: int,
) -> Trial:
    """The ``index``-th run of a campaign; the same arguments always give the same run."""
    rng = random.Random(f"nightplay-explore:{master_seed}:{index}")
    choice = starts[rng.randrange(len(starts))]
    seed = rng.randrange(2**31) if choice.vary_seed else default_seed
    start = Start(choice.name, seed, choice.checkpoint, choice.at, choice.commands)
    return Trial(index, start, plan_moves(rng, settings), settings.frames)


def plan_moves(rng: random.Random, settings: ExploreSettings) -> tuple[Move, ...]:
    """Random moves for one run, drawn from ``rng`` (so the same generator repeats them)."""
    kinds = [*settings.actions]
    if settings.clicks:
        kinds.append(CLICK)
    if settings.look_pixels:
        kinds.append(LOOK)
    return tuple(sorted(_move(rng, settings, kinds) for _ in range(settings.moves)))


def _move(rng: random.Random, settings: ExploreSettings, kinds: list[str]) -> Move:
    frame = rng.randrange(settings.frames)
    kind = kinds[rng.randrange(len(kinds))]
    if kind == CLICK:
        return Move(frame, f"click:#{rng.randrange(100)}", 1)
    if kind == LOOK:
        reach = settings.look_pixels
        return Move(frame, f"look:{rng.randint(-reach, reach)}:{rng.randint(-reach, reach)}", 1)
    return Move(frame, kind, rng.randint(settings.min_move_frames, settings.max_move_frames))


def is_pointer(action: str) -> bool:
    """A click or a mouse move: one event, nothing to release."""
    return action.startswith(("click:", "look:"))


def to_inputs(moves: Sequence[Move], base: int = 0) -> list[FrameInput]:
    """Press and release events, by absolute frame (``base`` is the start's frame)."""
    events: list[FrameInput] = []
    for move in moves:
        events.append(FrameInput(base + move.frame, move.action, True))
        if not is_pointer(move.action):
            events.append(FrameInput(base + move.frame + move.length, move.action, False))
    return sorted(events, key=lambda event: (event.frame, event.pressed))
