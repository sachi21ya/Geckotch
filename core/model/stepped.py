"""A game that advances only when told: frames, inputs and the events it reports (ADR-0014)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

from core.model.probe import JsonValue


@dataclass(frozen=True)
class GameLaunch:
    """How to start the game for one run."""

    seed: int
    render: bool = False  # draw frames (the screen watcher needs it); otherwise headless
    run_id: str = "run"  # keeps the game's own files of parallel runs apart
    parameters: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class FrameInput:
    """Press or release an input action just before ``frame`` (absolute frame number)."""

    frame: int
    action: str
    pressed: bool = True
    strength: float = 1.0


class GameEventKind(StrEnum):
    VIOLATION = "violation"  # an invariant broke
    STALL = "stall"  # the watched state stopped changing
    SCREEN = "screen"  # a watched screen is too dark or too flat
    SCENE = "scene"  # the scene changed


@dataclass(frozen=True)
class GameEvent:
    kind: GameEventKind
    frame: int
    scene: str
    data: Mapping[str, JsonValue] = field(default_factory=dict)


@dataclass(frozen=True)
class Advanced:
    """Where the game stands after advancing, and what it reported on the way."""

    frame: int
    scene: str
    events: tuple[GameEvent, ...] = ()


@dataclass(frozen=True)
class GameTestsRun:
    """What running the game's own tests left behind (ADR-0022)."""

    traces: tuple[Path, ...]  # one marked trace per process the tests ran in
    problems: tuple[str, ...] = ()  # English, e.g. a process that did not finish
