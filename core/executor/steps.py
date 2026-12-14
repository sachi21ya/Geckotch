"""Run one step: find the target, act, wait for expect, and dismiss interrupts (spec 6.1).

Every wait polls one snapshot at a time. While the target is missing or covered, or
the expectation does not hold, each poll also looks for interrupts (Q1 of T0-6).
An allowed interrupt is dismissed; before the action the whole step starts over, after
the action only the expectation is waited for again, so nothing is done twice (B4).
Dismiss steps run through the same code with a narrower watch (ADR-0012).
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, field

from core.conditions import Reading
from core.executor.errors import StepFailedError
from core.executor.interrupts import InterruptHandler, Watch
from core.executor.locate import match_text, match_ui_path, outermost_name, ui_path_of
from core.executor.settings import ExecutorSettings
from core.executor.snapshot import Snapshot, state_paths, take_snapshot, unmet_expectations
from core.executor.waiting import wait_until
from core.model import (
    SCREEN_STATE_PATH,
    AppState,
    Failure,
    FailureKind,
    HealCandidate,
    JsonValue,
    Phase,
    Point,
    Rect,
    StepResult,
    Strategy,
    UiNode,
)
from core.ports import ClockPort, DevicePort, ProbePort, RunEnvironmentError
from core.schema import InterruptDefinition, Step, parse_ui_path

_DIRECTIONS = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}
_DEAD_STATES = (AppState.CRASHED, AppState.NOT_RESPONDING)

type Matcher = Callable[[UiNode], list[UiNode]]


@dataclass(frozen=True)
class _Located:
    node: UiNode
    bounds: Rect
    strategy: Strategy
    failed: tuple[Strategy, ...]
    snapshot: Snapshot


@dataclass
class _Search:
    """What the latest poll saw while looking for a target, for the failure report."""

    snapshot: Snapshot | None = None
    ambiguous: dict[str, JsonValue] = field(default_factory=dict)
    blocked_by: str | None = None


@dataclass
class _Progress:
    """How far a step got. Kept on failure too: the verifier needs it (B7)."""

    strategy: Strategy | None = None
    heal: HealCandidate | None = None
    screen_before: str | None = None
    screen_after: str | None = None


class StepRunner:
    def __init__(
        self,
        device: DevicePort,
        probe: ProbePort,
        clock: ClockPort,
        settings: ExecutorSettings,
        *,
        interrupts: Mapping[str, InterruptDefinition],
        allowed: Collection[str],
        step_s: float,
        total_deadline: float,
    ) -> None:
        self._device = device
        self._probe = probe
        self._clock = clock
        self._settings = settings
        self._step_s = step_s
        self._total_deadline = total_deadline
        self._interrupts = InterruptHandler(
            interrupts,
            allowed,
            probe=probe,
            clock=clock,
            settings=settings,
            run_dismiss_step=self._run_dismiss_step,
        )

    def run(self, step: Step) -> StepResult:
        started = self._clock.monotonic()
        deadline = min(started + self._step_s, self._total_deadline)
        dismissed: list[str] = []
        progress = _Progress()
        failure = None
        try:
            self._execute(step, deadline, progress, self._interrupts.watch(deadline, dismissed))
        except StepFailedError as failed:
            failure = Failure(
                failed.kind, Phase.STEPS, failed.detail, step.id, failed.screen, failed.data
            )
        except RunEnvironmentError as error:
            kind = FailureKind.APP_CRASHED if self._app_dead() else FailureKind.ENVIRONMENT
            failure = Failure(kind, Phase.STEPS, str(error), step.id)
        return StepResult(
            step_id=step.id,
            intent=step.intent,
            action=step.action,
            passed=failure is None,
            duration_s=self._clock.monotonic() - started,
            strategy=progress.strategy,
            heal=progress.heal,
            interrupts=tuple(dismissed),
            screen_before=progress.screen_before,
            screen_after=progress.screen_after,
            failure=failure,
        )

    # --- one step ---------------------------------------------------------------------

    def _execute(self, step: Step, deadline: float, progress: _Progress, watch: Watch) -> None:
        paths = state_paths(step.expect) | self._interrupts.state_paths
        located: _Located | None = None
        if step.target is not None:
            located = self._locate(step, deadline, paths, watch)
            before = located.snapshot
            progress.strategy = located.strategy
            if located.failed:
                suggested = ui_path_of(before.tree, located.node.node_id)
                progress.heal = HealCandidate(step.id, located.strategy, located.failed, suggested)
        else:
            before = take_snapshot(self._probe, paths)
        progress.screen_before = before.screen
        expect_baseline = {path: before.reading(path) for path in state_paths(step.expect)}

        self._act(step, located)
        self._check_alive()

        if step.expect is None:
            screen = self._probe.read_state([SCREEN_STATE_PATH]).get(SCREEN_STATE_PATH)
            progress.screen_after = screen if isinstance(screen, str) else None
        else:
            progress.screen_after = self._wait_for_expect(
                step, deadline, paths, expect_baseline, progress, watch
            ).screen

    def _locate(self, step: Step, deadline: float, paths: set[str], watch: Watch) -> _Located:
        matchers = self._matchers(step)
        search = _Search()
        found: list[_Located] = []

        def attempt() -> bool:
            snapshot = take_snapshot(self._probe, paths)
            search.snapshot = snapshot
            located = self._find(snapshot, matchers, search)
            if located is not None:
                found.append(located)
                return True
            watch(snapshot, search.blocked_by is not None)
            return False

        if wait_until(self._clock, attempt, deadline, self._settings.poll_interval_s):
            return found[-1]
        screen = search.snapshot.screen if search.snapshot is not None else None
        if search.blocked_by is not None:
            raise self._timed_out(
                FailureKind.TARGET_BLOCKED,
                f"step {step.id}: the target is covered by {search.blocked_by}",
                deadline,
                screen,
                {"blocked_by": search.blocked_by},
            )
        if search.ambiguous:
            raise self._timed_out(
                FailureKind.TARGET_AMBIGUOUS,
                f"step {step.id}: the target matches more than one element",
                deadline,
                screen,
                {"matches": search.ambiguous},
            )
        tried: list[JsonValue] = [strategy.value for strategy, _ in matchers]
        raise self._timed_out(
            FailureKind.TARGET_NOT_FOUND,
            f"step {step.id}: the target was not found",
            deadline,
            screen,
            {"tried": tried},
        )

    def _matchers(self, step: Step) -> list[tuple[Strategy, Matcher]]:
        target = step.target
        assert target is not None
        matchers: list[tuple[Strategy, Matcher]] = []
        if target.ui is not None:
            ui_path = parse_ui_path(target.ui)
            matchers.append((Strategy.UI, lambda tree: match_ui_path(tree, ui_path)))
        if target.text is not None:
            text = target.text
            matchers.append((Strategy.TEXT, lambda tree: match_text(tree, text)))
        # image (template matching) and vision (LLM) come in later phases (B3).
        return matchers

    def _find(
        self, snapshot: Snapshot, matchers: list[tuple[Strategy, Matcher]], search: _Search
    ) -> _Located | None:
        search.ambiguous, search.blocked_by = {}, None
        failed: list[Strategy] = []
        for strategy, match in matchers:
            nodes = [node for node in match(snapshot.tree) if node.bounds is not None]
            if not nodes:
                failed.append(strategy)
                continue
            if len(nodes) > 1:
                search.ambiguous = {"strategy": strategy.value, "count": len(nodes)}
                return None
            node = nodes[0]
            assert node.bounds is not None
            hit = self._probe.hit_test(node.bounds.center())
            if node.node_id not in hit:
                search.blocked_by = outermost_name(snapshot.tree, hit) or "an unknown element"
                return None
            return _Located(node, node.bounds, strategy, tuple(failed), snapshot)
        return None

    def _act(self, step: Step, located: _Located | None) -> None:
        if step.action == "tap":
            assert located is not None
            self._device.tap(located.bounds.center())
        elif step.action == "input":
            assert located is not None
            assert step.value is not None
            self._device.tap(located.bounds.center())
            self._device.input_text(step.value)
        elif step.action == "swipe":
            assert step.direction is not None
            start, end = self._swipe_points(step.direction, located)
            self._device.swipe(start, end)
        elif step.action == "back":
            self._device.back()
        # "wait" does nothing: the step only waits for its expectation.

    def _swipe_points(self, direction: str, located: _Located | None) -> tuple[Point, Point]:
        if located is not None:
            area, ratio = located.bounds, self._settings.swipe_target_ratio
        else:
            size = self._device.screen_size()
            area, ratio = Rect(0, 0, size.width, size.height), self._settings.swipe_screen_ratio
        dx, dy = _DIRECTIONS[direction]
        center = area.center()
        half = (area.width if dx else area.height) * ratio / 2
        start = Point(center.x - dx * half, center.y - dy * half)
        end = Point(center.x + dx * half, center.y + dy * half)
        return start, end

    def _wait_for_expect(
        self,
        step: Step,
        deadline: float,
        paths: set[str],
        baseline: Mapping[str, Reading],
        progress: _Progress,
        watch: Watch,
    ) -> Snapshot:
        expect = step.expect
        assert expect is not None
        latest: list[tuple[Snapshot, list[str]]] = []

        def attempt() -> bool:
            snapshot = take_snapshot(self._probe, paths)
            unmet = unmet_expectations(expect, snapshot, baseline)
            latest[:] = [(snapshot, unmet)]
            progress.screen_after = snapshot.screen
            if not unmet:
                return True
            self._check_alive()
            watch(snapshot, False)
            return False

        if wait_until(self._clock, attempt, deadline, self._settings.poll_interval_s):
            return latest[0][0]
        snapshot, unmet = latest[0]
        unmet_values: list[JsonValue] = [*unmet]
        data: dict[str, JsonValue] = {"unmet": unmet_values}
        if expect.screen is not None:
            data["expected_screen"] = expect.screen
        raise self._timed_out(
            FailureKind.EXPECT_NOT_MET,
            f"step {step.id}: expected {', '.join(unmet)} did not hold",
            deadline,
            snapshot.screen,
            data,
        )

    # --- helpers ----------------------------------------------------------------------

    def _run_dismiss_step(self, step: Step, deadline: float, watch: Watch) -> None:
        self._execute(step, deadline, _Progress(), watch)

    def _app_dead(self) -> bool:
        try:
            return self._device.app_state() in _DEAD_STATES
        except RunEnvironmentError:
            return False

    def _check_alive(self) -> None:
        state = self._device.app_state()
        if state in _DEAD_STATES:
            raise StepFailedError(FailureKind.APP_CRASHED, f"the app is {state.value}")

    def _timed_out(
        self,
        kind: FailureKind,
        detail: str,
        deadline: float,
        screen: str | None,
        data: dict[str, JsonValue],
    ) -> StepFailedError:
        if deadline >= self._total_deadline:
            data = {**data, "waiting_for": kind.value}
            kind = FailureKind.TOTAL_TIMEOUT
        return StepFailedError(kind, detail, screen=screen, data=data)
