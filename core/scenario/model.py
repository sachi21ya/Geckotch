"""What one run of a scenario observed: steps, watcher findings and logs (ADR-0016)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

from core.i18n import Msg, t
from core.model import GameEvent, JsonValue, ProbeInfo
from core.model.results import Failure, RunLog, StepResult


class Watcher(StrEnum):
    ERROR = "error"
    MISSING = "missing"
    STALL = "stall"
    INVARIANT = "invariant"
    SCREEN = "screen"
    CRASH = "crash"

    @property
    def label(self) -> str:
        return t(_WATCHER_LABELS[self])


_WATCHER_LABELS = {
    Watcher.ERROR: Msg.WATCHER_ERROR,
    Watcher.MISSING: Msg.WATCHER_MISSING,
    Watcher.STALL: Msg.WATCHER_STALL,
    Watcher.INVARIANT: Msg.WATCHER_INVARIANT,
    Watcher.SCREEN: Msg.WATCHER_SCREEN,
    Watcher.CRASH: Msg.WATCHER_CRASH,
}


@dataclass(frozen=True)
class Finding:
    """Something a watcher saw. ``name`` says what, so that repeats can be matched."""

    watcher: Watcher
    name: str  # an invariant name, "until", "no_response", or a normalised log line
    message: str  # English, as the game or the engine said it
    frame: int | None = None
    scene: str | None = None
    step_id: str | None = None
    data: Mapping[str, JsonValue] = field(default_factory=dict)


@dataclass(frozen=True)
class ScenarioRun:
    scenario_id: str
    started_at: datetime
    duration_s: float
    probe: ProbeInfo | None
    steps: tuple[StepResult, ...]
    failure: Failure | None  # the first thing that stopped the run, findings included
    findings: tuple[Finding, ...]
    final_state: Mapping[str, JsonValue]
    logs: tuple[RunLog, ...]
    frames: int  # frames the game ran
    events: tuple[GameEvent, ...] = ()  # everything the addon reported, scenes included
