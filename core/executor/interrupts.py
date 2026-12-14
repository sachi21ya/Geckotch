"""Recognise interrupts in a snapshot and close the ones a test allows (B4, ADR-0004).

An interrupt shows when its ``detect`` holds. Allowed interrupts are closed by their
``dismiss`` steps; then the interrupt must be gone. Interrupts in the dictionary that
the test does not allow are never closed: the step fails, so that a new popup is
reported instead of hidden.

Popups can stack. While a dismiss step's own target is covered, the other interrupts
showing are handled first, so the topmost one is closed first (ADR-0012). Every
interrupt closed this way counts toward the per-step limit, which bounds the nesting.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping

from core.executor.errors import StepFailedError
from core.executor.settings import ExecutorSettings
from core.executor.snapshot import Snapshot, state_paths, take_snapshot, unmet_expectations
from core.executor.waiting import wait_until
from core.model import FailureKind
from core.ports import ClockPort, ProbePort
from core.schema import InterruptDefinition, Step

# Called on each poll of a step that did not succeed. ``blocked`` is True when the
# target was found but covered. Returns True when an interrupt was closed.
type Watch = Callable[[Snapshot, bool], bool]

# Runs one dismiss step against a deadline, handling interrupts through ``Watch``.
type DismissStep = Callable[[Step, float, Watch], None]

# Failures of a nested interrupt are reported as they are, not as a failed dismiss
# step of the interrupt underneath.
_PASSED_THROUGH = frozenset(
    {
        FailureKind.APP_CRASHED,
        FailureKind.INTERRUPT_NOT_ALLOWED,
        FailureKind.INTERRUPT_NOT_DISMISSED,
        FailureKind.TOO_MANY_INTERRUPTS,
    }
)


class InterruptHandler:
    def __init__(
        self,
        interrupts: Mapping[str, InterruptDefinition],
        allowed: Collection[str],
        *,
        probe: ProbePort,
        clock: ClockPort,
        settings: ExecutorSettings,
        run_dismiss_step: DismissStep,
    ) -> None:
        self._interrupts = dict(sorted(interrupts.items()))
        self._allowed = frozenset(allowed)
        self._probe = probe
        self._clock = clock
        self._settings = settings
        self._run_dismiss_step = run_dismiss_step
        self.state_paths = {
            path for interrupt in interrupts.values() for path in state_paths(interrupt.detect)
        }

    def watch(self, deadline: float, dismissed: list[str]) -> Watch:
        """The handling for one test step: close the first allowed interrupt showing.

        ``dismissed`` collects the interrupts closed in the step, in the order they closed.
        """
        return lambda snapshot, _blocked: self._handle(snapshot, deadline, dismissed, ())

    def _handle(
        self, snapshot: Snapshot, deadline: float, dismissed: list[str], closing: tuple[str, ...]
    ) -> bool:
        """``closing`` lists the interrupts whose dismiss steps are running, outermost first."""
        for interrupt_id, interrupt in self._interrupts.items():
            if interrupt_id in closing or unmet_expectations(interrupt.detect, snapshot, {}):
                continue
            if interrupt_id not in self._allowed:
                raise StepFailedError(
                    FailureKind.INTERRUPT_NOT_ALLOWED,
                    f"interrupt {interrupt_id} appeared but this test does not allow it",
                    screen=snapshot.screen,
                    data={"interrupt": interrupt_id},
                )
            if len(dismissed) + len(closing) >= self._settings.max_interrupts_per_step:
                raise StepFailedError(
                    FailureKind.TOO_MANY_INTERRUPTS,
                    f"more than {self._settings.max_interrupts_per_step} interrupts in one step",
                    screen=snapshot.screen,
                    data={"interrupts": [*dismissed, *closing, interrupt_id]},
                )
            self._dismiss(interrupt_id, interrupt, deadline, dismissed, (*closing, interrupt_id))
            dismissed.append(interrupt_id)
            return True
        return False

    def _dismiss(
        self,
        interrupt_id: str,
        interrupt: InterruptDefinition,
        deadline: float,
        dismissed: list[str],
        closing: tuple[str, ...],
    ) -> None:
        def watch(snapshot: Snapshot, blocked: bool) -> bool:
            # Only when the dismiss target is covered; an interrupt merely showing
            # underneath waits for its turn.
            return blocked and self._handle(snapshot, deadline, dismissed, closing)

        for step in interrupt.dismiss:
            try:
                self._run_dismiss_step(step, deadline, watch)
            except StepFailedError as failed:
                if failed.kind in _PASSED_THROUGH:
                    raise
                raise StepFailedError(
                    FailureKind.INTERRUPT_NOT_DISMISSED,
                    f"interrupt {interrupt_id}: dismiss step {step.id} failed: {failed.detail}",
                    screen=failed.screen,
                    data={"interrupt": interrupt_id, "step": step.id, "cause": failed.kind.value},
                ) from None
        paths = state_paths(interrupt.detect)

        def gone() -> bool:
            snapshot = take_snapshot(self._probe, paths)
            return bool(unmet_expectations(interrupt.detect, snapshot, {}))

        if not wait_until(self._clock, gone, deadline, self._settings.poll_interval_s):
            raise StepFailedError(
                FailureKind.INTERRUPT_NOT_DISMISSED,
                f"interrupt {interrupt_id} is still shown after its dismiss steps",
                data={"interrupt": interrupt_id},
            )
