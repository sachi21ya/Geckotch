"""Hooks through which the Recorder (T0-7) follows a run, for screenshots and progress."""

from __future__ import annotations

from typing import Protocol

from core.model import ExecutionResult, StepResult
from core.schema import Step, TestDefinition


class ExecutionObserver(Protocol):
    def run_started(self, test: TestDefinition) -> None: ...

    def step_started(self, step: Step) -> None: ...

    def step_finished(self, result: StepResult) -> None: ...

    def run_finished(self, result: ExecutionResult) -> None: ...


class NullObserver:
    def run_started(self, test: TestDefinition) -> None:
        pass

    def step_started(self, step: Step) -> None:
        pass

    def step_finished(self, result: StepResult) -> None:
        pass

    def run_finished(self, result: ExecutionResult) -> None:
        pass
