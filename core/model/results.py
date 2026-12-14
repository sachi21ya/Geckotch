"""What the executor observed while running one test (T0-6).

The executor records facts only. Whether the asserts hold, and how a failure is
classified, is decided by the verifier (T0-7) from these facts.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

from core.model.device import LogEntry
from core.model.probe import JsonValue, ProbeInfo


class FailureKind(StrEnum):
    ENVIRONMENT = "environment"  # a port raised RunEnvironmentError
    PROBE_NOT_READY = "probe_not_ready"  # hello never answered within the launch timeout
    PROBE_VERSION = "probe_version"  # the SDK speaks an unsupported protocol version
    FIXTURE_FAILED = "fixture_failed"
    APP_CRASHED = "app_crashed"
    TARGET_NOT_FOUND = "target_not_found"
    TARGET_AMBIGUOUS = "target_ambiguous"
    TARGET_BLOCKED = "target_blocked"  # something not in the interrupt dictionary covers it
    INTERRUPT_NOT_ALLOWED = "interrupt_not_allowed"
    INTERRUPT_NOT_DISMISSED = "interrupt_not_dismissed"
    TOO_MANY_INTERRUPTS = "too_many_interrupts"
    EXPECT_NOT_MET = "expect_not_met"
    TOTAL_TIMEOUT = "total_timeout"
    WATCHER = "watcher"  # a watcher of a frame-stepped game found something (ADR-0016)


class Phase(StrEnum):
    LAUNCH = "launch"
    FIXTURE = "fixture"
    STEPS = "steps"


class Strategy(StrEnum):
    """How the target of a step was found, in order of preference (B3)."""

    UI = "ui"
    TEXT = "text"


@dataclass(frozen=True)
class Failure:
    kind: FailureKind
    phase: Phase
    detail: str  # English, for logs and the technical part of the report
    step_id: str | None = None
    screen: str | None = None  # the screen when the failure was decided
    data: Mapping[str, JsonValue] = field(default_factory=dict)


@dataclass(frozen=True)
class HealCandidate:
    """A step passed only through a lower strategy: its target may need updating (spec 5.2)."""

    step_id: str
    used: Strategy
    failed: tuple[Strategy, ...]
    suggested_ui: str | None  # the UI path of the element that was actually used


@dataclass(frozen=True)
class StepResult:
    step_id: str
    intent: str
    action: str
    passed: bool
    duration_s: float
    strategy: Strategy | None = None
    heal: HealCandidate | None = None
    interrupts: tuple[str, ...] = ()  # ids of the interrupts dismissed during the step
    screen_before: str | None = None  # the screen when the action was performed
    screen_after: str | None = None
    failure: Failure | None = None


@dataclass(frozen=True)
class RunLog:
    where: str  # "launch", "fixture", a step id, or "finish"
    entry: LogEntry


@dataclass(frozen=True)
class ExecutionResult:
    test_id: str
    started_at: datetime
    duration_s: float
    probe: ProbeInfo | None
    steps: tuple[StepResult, ...]
    failure: Failure | None
    baseline: Mapping[str, JsonValue]  # asserted state after the fixture; missing paths absent
    final_state: Mapping[str, JsonValue]  # asserted state after the steps
    logs: tuple[RunLog, ...]

    @property
    def steps_passed(self) -> bool:
        return self.failure is None
