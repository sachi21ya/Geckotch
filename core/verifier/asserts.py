"""Check the asserts of a test against what the executor observed (spec 5.1, B6)."""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence

from core.conditions import MISSING, condition_holds
from core.i18n import Msg, t
from core.model import ExecutionResult, LogLevel, RunLog
from core.schema import Assert, LogAssert, StateCondition, TestDefinition
from core.verifier.model import AssertResult
from core.verifier.text import describe_condition, show


def evaluate_asserts(
    test: TestDefinition, result: ExecutionResult, project_ignore: Sequence[str]
) -> tuple[AssertResult, ...]:
    """Evaluate every assert. ``project_ignore`` is log.ignore of nightplay.yaml (ADR-0006)."""
    return evaluate_assert_list(test.asserts, result, project_ignore)


def evaluate_assert_list(
    asserts: Sequence[Assert], result: ExecutionResult, project_ignore: Sequence[str]
) -> tuple[AssertResult, ...]:
    """The same for asserts that do not come from a test definition (scenarios)."""
    results = []
    for index, check in enumerate(asserts, start=1):
        if check.state is not None:
            results.append(_state(index, check.state, result))
        elif check.log is not None:
            results.append(_log(index, check.log, result.logs, project_ignore))
    return tuple(results)


def ignored(message: str, patterns: Iterable[str]) -> bool:
    return any(re.search(pattern, message) for pattern in patterns)


def _state(index: int, condition: StateCondition, result: ExecutionResult) -> AssertResult:
    path = condition.path
    current = result.final_state.get(path, MISSING)
    baseline = result.baseline.get(path, MISSING)
    if condition_holds(condition, current, baseline):
        return AssertResult(index, "state", True)
    message = t(
        Msg.ASSERT_STATE_FAILED,
        index=index,
        path=path,
        condition=describe_condition(condition),
        actual=show(current),
        baseline=show(baseline),
    )
    data = {
        "path": path,
        "op": condition.op,
        "expected": condition.value,
        "actual": None if current is MISSING else current,
        "baseline": None if baseline is MISSING else baseline,
    }
    return AssertResult(index, "state", False, message, data)


def _log(
    index: int, check: LogAssert, logs: Sequence[RunLog], project_ignore: Sequence[str]
) -> AssertResult:
    level = LogLevel(check.level)
    patterns = [*project_ignore, *check.ignore]
    counted = [
        log
        for log in logs
        if log.entry.level.at_least(level) and not ignored(log.entry.message, patterns)
    ]
    if len(counted) <= check.max:
        return AssertResult(index, "log", True, data={"count": len(counted)})
    first = counted[0]
    message = t(
        Msg.ASSERT_LOG_FAILED,
        index=index,
        level=level.value,
        count=len(counted),
        max=check.max,
        first=f"[{first.where}] {first.entry.message}",
    )
    return AssertResult(index, "log", False, message, {"count": len(counted), "max": check.max})
