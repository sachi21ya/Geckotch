"""Run one scenario on a frame-stepped game and record what the watchers saw (ADR-0015, 0016).

The runner records facts only; the verdict comes from core.scenario.judge. It stops at
the first finding: a broken game rarely gets better, and every frame costs time.
"""

from __future__ import annotations

import contextlib
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from core.conditions import MISSING, condition_holds
from core.model import Advanced, FrameInput, GameEvent, GameLaunch, JsonValue, LogEntry, ProbeInfo
from core.model.results import Failure, FailureKind, Phase, RunLog, StepResult
from core.ports import (
    ClockPort,
    GameStoppedError,
    ProbeCommandError,
    RunEnvironmentError,
    SteppedGamePort,
)
from core.scenario.model import Finding, ScenarioRun, Watcher
from core.scenario.watch import findings_from_events, findings_from_logs
from core.schema import ScenarioDefinition, ScenarioStep

ADVANCE = "advance"  # StepResult.action of every scenario step
# The probe's own commands for what a coding agent writes (ADR-0058).
EVAL, WATCH = "np.eval", "np.watch"


@dataclass(frozen=True)
class RunSettings:
    chunk_frames: int = 15
    log_ignore: tuple[str, ...] = ()


class _StopRunError(Exception):
    """Ends the run early; the failure has already been recorded."""


class ScenarioRunner:
    def __init__(self, game: SteppedGamePort, clock: ClockPort, settings: RunSettings) -> None:
        self._game = game
        self._clock = clock
        self._settings = settings

    def run(
        self,
        scenario: ScenarioDefinition,
        launch: GameLaunch,
        *,
        before_close: Callable[[SteppedGamePort], None] | None = None,
    ) -> ScenarioRun:
        """``before_close`` runs on the game after a clean run, before it closes
        (``nightplay checkpoint --scenario`` saves the state there)."""
        run = _Run(self._game, self._clock, self._settings, scenario)
        run.before_close = before_close
        return run.execute(launch)


class _Run:
    def __init__(
        self,
        game: SteppedGamePort,
        clock: ClockPort,
        settings: RunSettings,
        scenario: ScenarioDefinition,
    ) -> None:
        self.game, self.clock, self.settings, self.scenario = game, clock, settings, scenario
        self.started_at = clock.now()
        self.t0 = clock.monotonic()
        self.probe: ProbeInfo | None = None
        self.steps: list[StepResult] = []
        self.failure: Failure | None = None
        self.findings: list[Finding] = []
        self.logs: list[RunLog] = []
        self.events: list[GameEvent] = []
        self.frame = 0
        self.scene = ""
        self.final_state: dict[str, JsonValue] = {}
        self.before_close: Callable[[SteppedGamePort], None] | None = None

    def execute(self, launch: GameLaunch) -> ScenarioRun:
        try:
            self._launch(launch)
            self._fixture()
            self._watch()
            for step in self.scenario.steps:
                self._step(step)
            self.final_state = self._read(self._assert_paths(), "finish")
        except _StopRunError:
            pass
        finally:
            self._close()
        return ScenarioRun(
            scenario_id=self.scenario.id,
            started_at=self.started_at,
            duration_s=self.clock.monotonic() - self.t0,
            probe=self.probe,
            steps=tuple(self.steps),
            failure=self.failure,
            findings=tuple(self.findings),
            final_state=self.final_state,
            logs=tuple(self.logs),
            frames=self.frame,
            events=tuple(self.events),
        )

    # --- phases -------------------------------------------------------------------

    def _launch(self, launch: GameLaunch) -> None:
        try:
            self.probe = self.game.launch(launch)
            self.scene = self.game.scene()
        except RunEnvironmentError as error:
            self._fail(Failure(FailureKind.ENVIRONMENT, Phase.LAUNCH, str(error)))
        except GameStoppedError as error:
            self._stopped(error, "launch", None)

    def _fixture(self) -> None:
        for index, command in enumerate(self.scenario.fixture, start=1):
            try:
                self.game.run_command(command.command, command.args)
            except ProbeCommandError as error:
                data: dict[str, JsonValue] = {"index": index, "command": command.command}
                self._fail(
                    Failure(FailureKind.FIXTURE_FAILED, Phase.FIXTURE, str(error), data=data)
                )
            except RunEnvironmentError as error:
                self._fail(Failure(FailureKind.ENVIRONMENT, Phase.FIXTURE, str(error)))
            except GameStoppedError as error:
                self._stopped(error, "fixture", None)
            self._collect_logs("fixture", None)
        try:
            self.scene = self.game.scene()
        except (RunEnvironmentError, GameStoppedError) as error:
            self._fail(Failure(FailureKind.ENVIRONMENT, Phase.FIXTURE, str(error)))

    def _watch(self) -> None:
        for name, expr in self.scenario.watch.items():
            try:
                self.game.run_command(WATCH, {"name": name, "expr": expr})
            except ProbeCommandError as error:
                finding = Finding(
                    Watcher.MISSING, "watch", f"{name}: {expr}: {error}", self.frame, self.scene
                )
                self.findings.append(finding)
                data: dict[str, JsonValue] = {"watcher": finding.watcher.value, "name": "watch"}
                self._fail(Failure(FailureKind.WATCHER, Phase.FIXTURE, finding.message, data=data))
            except RunEnvironmentError as error:
                self._fail(Failure(FailureKind.ENVIRONMENT, Phase.FIXTURE, str(error)))
            except GameStoppedError as error:
                self._stopped(error, "fixture", None)

    def _do(self, step: ScenarioStep, start_clock: float, scene_before: str) -> None:
        for expr in step.do:
            try:
                self.game.run_command(EVAL, {"expr": expr})
            except ProbeCommandError as error:
                finding = Finding(
                    Watcher.MISSING, "do", f"{expr}: {error}", self.frame, self.scene, step.id
                )
                self._found(step, [finding], start_clock, scene_before)
            except GameStoppedError as error:
                self._stopped(error, step.id, step, start_clock, scene_before)
            except RunEnvironmentError as error:
                failure = Failure(FailureKind.ENVIRONMENT, Phase.STEPS, str(error), step_id=step.id)
                self._record_step(step, start_clock, scene_before, failure)
                self._fail(failure)

    def _step(self, step: ScenarioStep) -> None:
        start_clock = self.clock.monotonic()
        start_frame = self.frame
        scene_before = self.scene
        self._do(step, start_clock, scene_before)
        pending = sorted(
            (
                FrameInput(start_frame + e.frame, e.action, e.pressed, e.strength)
                for e in step.inputs
            ),
            key=lambda item: item.frame,
        )
        while not self._until_holds(step):
            used = self.frame - start_frame
            if used >= step.max_frames:
                detail = f"until did not hold within {step.max_frames} frames"
                finding = Finding(Watcher.STALL, "until", detail, self.frame, self.scene, step.id)
                self._found(step, [finding], start_clock, scene_before)
            if self.clock.monotonic() - self.t0 > self.scenario.timeouts.total_s:
                failure = Failure(
                    FailureKind.TOTAL_TIMEOUT, Phase.STEPS, "total_s", step_id=step.id
                )
                self._record_step(step, start_clock, scene_before, failure)
                self._fail(failure)
            chunk = min(self.settings.chunk_frames, step.max_frames - used)
            due = [event for event in pending if event.frame < self.frame + chunk]
            pending = pending[len(due) :]
            advanced = self._advance(step, chunk, due, start_clock, scene_before)
            self.frame, self.scene = advanced.frame, advanced.scene
            self.events.extend(advanced.events)
            found = findings_from_events(advanced.events, step.id)
            found += self._collect_logs(step.id, step.id)
            if found:
                self._found(step, found, start_clock, scene_before)
        self._record_step(step, start_clock, scene_before, None)

    def _advance(
        self,
        step: ScenarioStep,
        chunk: int,
        due: Sequence[FrameInput],
        start_clock: float,
        scene_before: str,
    ) -> Advanced:
        try:
            return self.game.advance(chunk, due)
        except GameStoppedError as error:
            self._stopped(error, step.id, step, start_clock, scene_before)
        except RunEnvironmentError as error:
            failure = Failure(FailureKind.ENVIRONMENT, Phase.STEPS, str(error), step_id=step.id)
            self._record_step(step, start_clock, scene_before, failure)
            self._fail(failure)
        raise AssertionError("unreachable")  # pragma: no cover

    def _until_holds(self, step: ScenarioStep) -> bool:
        until = step.until
        if until is None:  # a step that only does something
            return True
        if until.screen is not None and self.scene != until.screen:
            return False
        if until.state is not None:
            values = self._read([until.state.path], step.id, step)
            current = values.get(until.state.path, MISSING)
            if not condition_holds(until.state, current):
                return False
        if until.expr is not None:
            try:
                return bool(self.game.run_command(EVAL, {"expr": until.expr}))
            except ProbeCommandError:
                return False  # not there yet: a node the step is waiting for, say
            except GameStoppedError as error:
                self._stopped(error, step.id, step)
            except RunEnvironmentError as error:
                self._fail(Failure(FailureKind.ENVIRONMENT, Phase.STEPS, str(error)))
        return True

    def _close(self) -> None:
        with contextlib.suppress(_StopRunError):
            self._collect_logs("finish", None)
        if self.before_close is not None and self.failure is None and not self.findings:
            self.before_close(self.game)
        with contextlib.suppress(RunEnvironmentError, GameStoppedError):
            self.game.close()

    # --- helpers ------------------------------------------------------------------

    def _read(
        self, paths: Sequence[str], where: str, step: ScenarioStep | None = None
    ) -> dict[str, JsonValue]:
        if not paths:
            return {}
        try:
            return self.game.read_state(paths)
        except GameStoppedError as error:
            self._stopped(error, where, step)
        except RunEnvironmentError as error:
            self._fail(Failure(FailureKind.ENVIRONMENT, Phase.STEPS, str(error)))
        raise AssertionError("unreachable")  # pragma: no cover

    def _assert_paths(self) -> list[str]:
        """What the end of the run is read for: the asserted states and the watched values."""
        asserted = [check.state.path for check in self.scenario.asserts if check.state is not None]
        return asserted + [f"watch.{name}" for name in self.scenario.watch]

    def _collect_logs(self, where: str, step_id: str | None) -> list[Finding]:
        try:
            entries: list[LogEntry] = self.game.read_logs()
        except (RunEnvironmentError, GameStoppedError):
            return []
        self.logs.extend(RunLog(where, entry) for entry in entries)
        return findings_from_logs(
            entries,
            self.settings.log_ignore,
            frame=self.frame,
            scene=self.scene,
            step_id=step_id,
        )

    def _stopped(
        self,
        error: GameStoppedError,
        where: str,
        step: ScenarioStep | None,
        start_clock: float | None = None,
        scene_before: str = "",
    ) -> None:
        if error.exited:
            finding = Finding(
                Watcher.CRASH,
                "exited",
                str(error),
                self.frame,
                self.scene,
                step.id if step else None,
                {"exit_code": error.exit_code},
            )
        else:
            finding = Finding(
                Watcher.STALL,
                "no_response",
                str(error),
                self.frame,
                self.scene,
                step.id if step else None,
            )
        found = [finding, *self._collect_logs(where, step.id if step else None)]
        if step is not None and start_clock is not None:
            self._found(step, found, start_clock, scene_before)
        self.findings.extend(found)
        phase = Phase.LAUNCH if where == "launch" else Phase.FIXTURE
        data: dict[str, JsonValue] = {"watcher": finding.watcher.value, "name": finding.name}
        self._fail(Failure(FailureKind.WATCHER, phase, finding.message, data=data))

    def _found(
        self, step: ScenarioStep, found: list[Finding], start_clock: float, scene_before: str
    ) -> None:
        self.findings.extend(found)
        first = found[0]
        failure = Failure(
            FailureKind.WATCHER,
            Phase.STEPS,
            f"{first.watcher.value}: {first.name}",
            step_id=step.id,
            screen=first.scene,
            data={"watcher": first.watcher.value, "name": first.name, "frame": first.frame},
        )
        self._record_step(step, start_clock, scene_before, failure)
        self._fail(failure)

    def _record_step(
        self, step: ScenarioStep, start_clock: float, scene_before: str, failure: Failure | None
    ) -> None:
        self.steps.append(
            StepResult(
                step_id=step.id,
                intent=step.intent,
                action=ADVANCE,
                passed=failure is None,
                duration_s=self.clock.monotonic() - start_clock,
                screen_before=scene_before,
                screen_after=self.scene,
                failure=failure,
            )
        )

    def _fail(self, failure: Failure) -> None:
        if self.failure is None:
            self.failure = failure
        raise _StopRunError
