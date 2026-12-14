"""Run a set of tests with retries and keep everything the report needs (T0-8, B8).

For each test: run an attempt, judge it, record its evidence under
``<test id>/attempt-<n>/``, and run again while the retry policy says so; then
conclude. The artifact store's root is the run folder.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime

from core.executor import Executor, ExecutorSettings
from core.model import ExecutionResult, LaunchOptions
from core.ports import ArtifactStorePort, ClockPort, DevicePort, ProbePort, VideoEncoderPort
from core.recorder import AttemptRecord, Recorder
from core.schema import TestDefinition
from core.suite import Suite
from core.verifier import Status, TestOutcome, Verdict, conclude, judge, should_retry


@dataclass(frozen=True)
class AttemptReport:
    number: int
    result: ExecutionResult
    verdict: Verdict
    record: AttemptRecord


@dataclass(frozen=True)
class TestReport:
    __test__ = False  # not a pytest test class

    test_id: str
    title: str
    source: str
    tags: tuple[str, ...]
    outcome: TestOutcome
    attempts: tuple[AttemptReport, ...]

    @property
    def duration_s(self) -> float:
        return sum(attempt.result.duration_s for attempt in self.attempts)


@dataclass(frozen=True)
class RunSummary:
    run_id: str
    started_at: datetime
    duration_s: float
    target: str
    parameters: Mapping[str, str]
    tests: tuple[TestReport, ...] = field(default=())

    def counts(self) -> dict[str, int]:
        """Tests per result: "passed", "flaky", and each failure category."""
        counter: Counter[str] = Counter()
        for report in self.tests:
            outcome = report.outcome
            if outcome.status is Status.FAILED and outcome.category is not None:
                counter[outcome.category.value] += 1
            else:
                counter[outcome.status.value] += 1
        return dict(counter)

    @property
    def all_passed(self) -> bool:
        """Flaky tests and environment retries do not fail a run (T0-8 Q4)."""
        return all(report.outcome.status is not Status.FAILED for report in self.tests)


type Progress = Callable[[int, int, TestReport], None]


class SuiteRunner:
    def __init__(
        self,
        device: DevicePort,
        probe: ProbePort,
        clock: ClockPort,
        artifacts: ArtifactStorePort,
        *,
        video: VideoEncoderPort | None = None,
        settings: ExecutorSettings | None = None,
    ) -> None:
        self._device = device
        self._probe = probe
        self._clock = clock
        self._artifacts = artifacts
        self._video = video
        self._settings = settings

    def run(
        self,
        suite: Suite,
        tests: Sequence[TestDefinition],
        *,
        run_id: str,
        target: str,
        launch: LaunchOptions | None = None,
        progress: Progress | None = None,
    ) -> RunSummary:
        options = launch or LaunchOptions()
        started_at = self._clock.now()
        started = self._clock.monotonic()
        reports = []
        for index, test in enumerate(tests, start=1):
            report = self._run_test(suite, test, options)
            reports.append(report)
            if progress is not None:
                progress(index, len(tests), report)
        return RunSummary(
            run_id=run_id,
            started_at=started_at,
            duration_s=self._clock.monotonic() - started,
            target=target,
            parameters=dict(options.parameters),
            tests=tuple(reports),
        )

    def _run_test(self, suite: Suite, test: TestDefinition, launch: LaunchOptions) -> TestReport:
        attempts: list[AttemptReport] = []
        while True:
            number = len(attempts) + 1
            recorder = Recorder(
                self._device,
                self._probe,
                self._artifacts,
                f"{test.id}/attempt-{number}",
                video=self._video,
            )
            executor = Executor(
                self._device,
                self._probe,
                self._clock,
                interrupts=suite.interrupts,
                settings=self._settings,
                observer=recorder,
            )
            result = executor.run(
                test, allowed_interrupts=suite.allowed_interrupts(test), launch=launch
            )
            verdict = judge(
                test,
                result,
                project_ignore=suite.project.log.ignore,
                known_screens=suite.known_screens,
            )
            record = recorder.finish(test, result, verdict)
            attempts.append(AttemptReport(number, result, verdict, record))
            if not should_retry([attempt.verdict for attempt in attempts]):
                break
        return TestReport(
            test_id=test.id,
            title=test.title,
            source=suite.test_sources.get(test.id, ""),
            tags=tuple(test.tags),
            outcome=conclude([attempt.verdict for attempt in attempts]),
            attempts=tuple(attempts),
        )
