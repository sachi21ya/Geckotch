"""Run one test definition deterministically, step by step (spec 4.1, 6.1, T0-6).

Order: launch and wait for the probe; run the fixture; read the asserted state as the
baseline; run the steps; read the asserted state again. The executor only observes:
the verifier (T0-7) decides whether the asserts hold and classifies failures.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from contextlib import suppress
from datetime import datetime

from core.executor.errors import StepFailedError
from core.executor.observer import ExecutionObserver, NullObserver
from core.executor.settings import ExecutorSettings
from core.executor.steps import StepRunner
from core.executor.waiting import wait_until
from core.model import (
    AppState,
    ExecutionResult,
    Failure,
    FailureKind,
    JsonValue,
    LaunchOptions,
    Phase,
    ProbeInfo,
    RunLog,
    StepResult,
)
from core.ports import (
    ClockPort,
    DevicePort,
    PortError,
    ProbeCommandError,
    ProbePort,
    ProbeUnavailableError,
    RunEnvironmentError,
)
from core.schema import FixtureCommand, InterruptDefinition, TestDefinition

PROTOCOL_VERSION = 1
_DEAD_STATES = (AppState.CRASHED, AppState.NOT_RESPONDING)


class Executor:
    def __init__(
        self,
        device: DevicePort,
        probe: ProbePort,
        clock: ClockPort,
        *,
        interrupts: Mapping[str, InterruptDefinition],
        settings: ExecutorSettings | None = None,
        observer: ExecutionObserver | None = None,
    ) -> None:
        self.device = device
        self.probe = probe
        self.clock = clock
        self.interrupts = dict(interrupts)
        self.settings = settings or ExecutorSettings()
        self.observer = observer or NullObserver()

    def run(
        self,
        test: TestDefinition,
        *,
        allowed_interrupts: Collection[str],
        launch: LaunchOptions | None = None,
    ) -> ExecutionResult:
        """Run ``test`` once. ``allowed_interrupts`` already includes interrupts.always."""
        run = _Run(self, test, frozenset(allowed_interrupts), launch or LaunchOptions())
        return run.execute()


class _Run:
    """The state of one run of one test."""

    def __init__(
        self,
        executor: Executor,
        test: TestDefinition,
        allowed: frozenset[str],
        launch: LaunchOptions,
    ) -> None:
        self.device = executor.device
        self.probe = executor.probe
        self.clock = executor.clock
        self.settings = executor.settings
        self.observer = executor.observer
        self.interrupts = executor.interrupts
        self.test = test
        self.allowed = allowed
        self.launch_options = launch
        self.logs: list[RunLog] = []
        self.steps: list[StepResult] = []
        self.asserted_paths = sorted(
            {check.state.path for check in test.asserts if check.state is not None}
        )

    def execute(self) -> ExecutionResult:
        started_at = self.clock.now()
        started = self.clock.monotonic()
        self.observer.run_started(self.test)
        probe_info: ProbeInfo | None = None
        failure: Failure | None = None
        baseline: dict[str, JsonValue] = {}
        final: dict[str, JsonValue] = {}
        try:
            probe_info = self._launch()
            total_deadline = self.clock.monotonic() + self.test.timeouts.total_s
            self._fixture(total_deadline)
            baseline = self._read_asserted_state()
            failure = self._steps(total_deadline)
            if failure is None:
                final = self._read_asserted_state()
            else:
                # Best effort: after a crash the state is unreadable, and the step's
                # own failure is what matters.
                with suppress(PortError):
                    final = (
                        self.probe.read_state(self.asserted_paths) if self.asserted_paths else {}
                    )
        except StepFailedError as failed:
            failure = Failure(failed.kind, failed.phase, failed.detail, data=failed.data)
        finally:
            self._drain_logs("finish")
            with suppress(PortError):
                self.device.close_app()
        result = ExecutionResult(
            test_id=self.test.id,
            started_at=started_at,
            duration_s=self.clock.monotonic() - started,
            probe=probe_info,
            steps=tuple(self.steps),
            failure=failure,
            baseline=baseline,
            final_state=final,
            logs=tuple(self.logs),
        )
        self.observer.run_finished(result)
        return result

    # --- phases -----------------------------------------------------------------------

    def _launch(self) -> ProbeInfo:
        try:
            self.device.launch_app(self.launch_options)
        except RunEnvironmentError as error:
            raise _failed(Phase.LAUNCH, FailureKind.ENVIRONMENT, str(error)) from None
        answers: list[ProbeInfo] = []

        def ready() -> bool:
            try:
                answers.append(self.probe.hello())
            except ProbeUnavailableError:
                if self.device.app_state() in _DEAD_STATES:
                    raise _failed(
                        Phase.LAUNCH, FailureKind.APP_CRASHED, "the app died while starting"
                    ) from None
                return False
            return True

        timeout_s = self.settings.launch_timeout_s
        if not wait_until(
            self.clock, ready, self.clock.monotonic() + timeout_s, self.settings.poll_interval_s
        ):
            raise _failed(
                Phase.LAUNCH,
                FailureKind.PROBE_NOT_READY,
                f"the probe did not answer within {timeout_s:g} s",
            )
        self._drain_logs("launch")
        info = answers[-1]
        if info.protocol_version != PROTOCOL_VERSION:
            raise _failed(
                Phase.LAUNCH,
                FailureKind.PROBE_VERSION,
                f"the probe speaks protocol v{info.protocol_version}, not v{PROTOCOL_VERSION}",
                {"protocol_version": info.protocol_version},
            )
        return info

    def _fixture(self, total_deadline: float) -> None:
        for number, command in enumerate(self.test.fixture, start=1):
            if self.clock.monotonic() >= total_deadline:
                raise _failed(Phase.FIXTURE, FailureKind.TOTAL_TIMEOUT, "total_s ran out")
            try:
                self._run_fixture_command(command)
            except (ProbeCommandError, ValueError) as error:
                raise _failed(
                    Phase.FIXTURE,
                    FailureKind.FIXTURE_FAILED,
                    f"fixture {number} ({command.command}): {error}",
                    {"index": number, "command": command.command},
                ) from None
            except RunEnvironmentError as error:
                raise self._environment(Phase.FIXTURE, error) from None
        self._drain_logs("fixture")

    def _run_fixture_command(self, command: FixtureCommand) -> None:
        """time.freeze and rng.seed are reserved names for the probe's own methods."""
        args = command.args
        if command.command == "time.freeze":
            at = args.get("at")
            if not isinstance(at, str):
                raise ValueError("time.freeze needs args.at as an ISO 8601 date-time")
            moment = datetime.fromisoformat(at)
            if moment.tzinfo is None:
                raise ValueError("time.freeze needs a timezone offset in args.at, e.g. +09:00")
            self.probe.freeze_time(moment)
        elif command.command == "rng.seed":
            seed = args.get("seed")
            if not isinstance(seed, int) or isinstance(seed, bool):
                raise ValueError("rng.seed needs args.seed as an integer")
            self.probe.seed_rng(seed)
        else:
            self.probe.run_command(command.command, args)

    def _read_asserted_state(self) -> dict[str, JsonValue]:
        if not self.asserted_paths:
            return {}
        try:
            return self.probe.read_state(self.asserted_paths)
        except RunEnvironmentError as error:
            raise self._environment(Phase.FIXTURE, error) from None

    def _steps(self, total_deadline: float) -> Failure | None:
        runner = StepRunner(
            self.device,
            self.probe,
            self.clock,
            self.settings,
            interrupts=self.interrupts,
            allowed=self.allowed,
            step_s=self.test.timeouts.step_s,
            total_deadline=total_deadline,
        )
        for step in self.test.steps:
            self.observer.step_started(step)
            result = runner.run(step)
            self.steps.append(result)
            self._drain_logs(step.id)
            self.observer.step_finished(result)
            if result.failure is not None:
                return result.failure
        return None

    # --- helpers ----------------------------------------------------------------------

    def _drain_logs(self, where: str) -> None:
        with suppress(PortError):
            self.logs.extend(RunLog(where, entry) for entry in self.device.read_logs())

    def _environment(self, phase: Phase, error: RunEnvironmentError) -> StepFailedError:
        dead = False
        with suppress(PortError):
            dead = self.device.app_state() in _DEAD_STATES
        kind = FailureKind.APP_CRASHED if dead else FailureKind.ENVIRONMENT
        return _failed(phase, kind, str(error))


def _failed(
    phase: Phase, kind: FailureKind, detail: str, data: Mapping[str, JsonValue] | None = None
) -> StepFailedError:
    return StepFailedError(kind, detail, phase=phase, data=data)
