"""The verdict on one scenario run, in the same shape as a test's (ADR-0016)."""

from __future__ import annotations

from collections.abc import Sequence

from core.i18n import Msg, t
from core.model.results import ExecutionResult, FailureKind
from core.scenario.model import Finding, ScenarioRun, Watcher
from core.schema import ScenarioDefinition
from core.verifier.asserts import evaluate_assert_list
from core.verifier.model import Category, Confidence, FailureKey, Verdict
from core.verifier.text import phase_label, where_label

_HIGH = frozenset({Watcher.ERROR, Watcher.MISSING, Watcher.INVARIANT, Watcher.CRASH})
_ENVIRONMENT = frozenset({FailureKind.ENVIRONMENT, FailureKind.PROBE_NOT_READY})
_SHOWN = 3  # findings quoted in the reasons; the rest are in the evidence file
_SUGGESTIONS = {
    Watcher.INVARIANT: Msg.SUGGEST_INVARIANT,
    Watcher.STALL: Msg.SUGGEST_STALL,
    Watcher.SCREEN: Msg.SUGGEST_SCREEN,
}


def to_execution_result(run: ScenarioRun) -> ExecutionResult:
    """The run as an executor result, so the report and the retry rules can use it."""
    return ExecutionResult(
        test_id=run.scenario_id,
        started_at=run.started_at,
        duration_s=run.duration_s,
        probe=run.probe,
        steps=run.steps,
        failure=run.failure,
        baseline={},
        final_state=run.final_state,
        logs=run.logs,
    )


def judge_scenario(
    scenario: ScenarioDefinition, run: ScenarioRun, project_ignore: Sequence[str] = ()
) -> Verdict:
    failure = run.failure
    if run.findings:
        return _findings_verdict(run.findings)
    if failure is not None:
        phase = phase_label(failure.phase)
        if failure.kind in _ENVIRONMENT:
            reason = t(Msg.REASON_ENVIRONMENT, phase=phase, detail=failure.detail)
            key = FailureKey(Category.ENVIRONMENT, failure.kind.value, failure.phase.value)
            return Verdict(False, Category.ENVIRONMENT, None, (reason,), key=key)
        if failure.kind is FailureKind.FIXTURE_FAILED:
            reason = t(
                Msg.REASON_FIXTURE_FAILED,
                index=failure.data.get("index", "?"),
                command=failure.data.get("command", "?"),
                detail=failure.detail,
            )
            key = FailureKey(Category.TEST_BROKEN, failure.kind.value, "fixture")
            suggestion = (t(Msg.SUGGEST_FIX_FIXTURE),)
            return Verdict(
                False, Category.TEST_BROKEN, Confidence.MEDIUM, (reason,), suggestion, key=key
            )
        step = failure.step_id or failure.phase.value
        reason = t(Msg.REASON_SCENARIO_TIMEOUT, step=step)
        key = FailureKey(Category.NEEDS_REVIEW, failure.kind.value, step)
        return Verdict(False, Category.NEEDS_REVIEW, Confidence.LOW, (reason,), key=key)
    asserts = evaluate_assert_list(scenario.asserts, to_execution_result(run), project_ignore)
    broken = [result for result in asserts if not result.passed]
    if broken:
        reasons = tuple(result.message for result in broken)
        key = FailureKey(
            Category.PRODUCT_BUG, "assert_" + broken[0].kind, f"assert-{broken[0].index}"
        )
        return Verdict(
            False, Category.PRODUCT_BUG, Confidence.HIGH, reasons, asserts=asserts, key=key
        )
    return Verdict(True, asserts=asserts)


def describe(finding: Finding) -> str:
    """One Japanese line: which watcher, what, and where."""
    where = t(
        Msg.WATCH_WHERE,
        scene=finding.scene or "?",
        frame=finding.frame if finding.frame is not None else "?",
        step=where_label(finding.step_id) if finding.step_id else "?",
    )
    detail = finding.message.splitlines()[0] if finding.message else ""
    return t(
        Msg.REASON_WATCHER,
        watcher=finding.watcher.label,
        name=finding.name,
        where=where,
        detail=detail,
    )


def _findings_verdict(findings: Sequence[Finding]) -> Verdict:
    first = findings[0]
    confidence = Confidence.HIGH if first.watcher in _HIGH else Confidence.MEDIUM
    reasons = [describe(finding) for finding in findings[:_SHOWN]]
    if len(findings) > _SHOWN:
        reasons.append(t(Msg.REASON_MORE_FINDINGS, count=len(findings) - _SHOWN))
    suggestion = _SUGGESTIONS.get(first.watcher)
    suggestions = (t(suggestion, name=first.name),) if suggestion is not None else ()
    key = FailureKey(Category.PRODUCT_BUG, "watcher_" + first.watcher.value, first.name)
    return Verdict(False, Category.PRODUCT_BUG, confidence, tuple(reasons), suggestions, key=key)
