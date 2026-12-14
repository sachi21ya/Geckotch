"""Classify one attempt of a test by rules (spec 6.3, B4, B7, ADR-0005).

The rules run in order and the first that applies decides. No LLM is called here:
what the rules cannot decide is "needs review", for a person, and from T2-6 for the
Judge, to look at.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass

from core.i18n import Msg, t
from core.model import (
    ExecutionResult,
    Failure,
    FailureKind,
    HealCandidate,
    RunLog,
    StepResult,
    Strategy,
)
from core.schema import Step, TestDefinition
from core.verifier.asserts import evaluate_asserts, ignored
from core.verifier.model import Category, Confidence, FailureKey, Verdict
from core.verifier.text import phase_label, show, where_label

# Log sources that mean the app crashed or threw an uncaught exception (ADR-0009).
CRASH_SOURCES = frozenset({"uncaught", "crash", "anr"})

_ENVIRONMENT_KINDS = frozenset(
    {FailureKind.ENVIRONMENT, FailureKind.PROBE_NOT_READY, FailureKind.PROBE_VERSION}
)


@dataclass(frozen=True)
class _Case:
    """The facts of one failed step, gathered for the rules."""

    failure: Failure
    step: Step | None
    result: StepResult | None
    intent: str
    where: str


def judge(
    test: TestDefinition,
    result: ExecutionResult,
    *,
    project_ignore: Sequence[str] = (),
    known_screens: Collection[str] = (),
) -> Verdict:
    """The verdict on one attempt. ``known_screens`` are the screens the suite names (Q1)."""
    heal = tuple(step.heal for step in result.steps if step.passed and step.heal is not None)
    extra = tuple(_heal_suggestion(candidate) for candidate in heal)

    failure = result.failure
    if failure is not None and failure.kind is FailureKind.APP_CRASHED:
        where = failure.step_id or failure.phase.value
        reason = t(Msg.REASON_CRASH, where=where_label(where))
        return _failed(
            Category.PRODUCT_BUG, Confidence.HIGH, (reason,), (), "app_crashed", where, heal, extra
        )
    crash = _crash_log(result.logs, project_ignore)
    if crash is not None:
        reason = t(Msg.REASON_UNCAUGHT, where=where_label(crash.where), message=crash.entry.message)
        return _failed(
            Category.PRODUCT_BUG,
            Confidence.HIGH,
            (reason,),
            (),
            "uncaught",
            crash.where,
            heal,
            extra,
        )
    if failure is not None:
        case = _case(test, result, failure)
        verdict = _classify_failure(case, test, frozenset(known_screens))
        return Verdict(
            passed=False,
            category=verdict.category,
            confidence=verdict.confidence,
            reasons=verdict.reasons,
            suggestions=verdict.suggestions + extra,
            key=verdict.key,
            heal=heal,
        )

    asserts = evaluate_asserts(test, result, project_ignore)
    failed = [check for check in asserts if not check.passed]
    if not failed:
        return Verdict(passed=True, asserts=asserts, suggestions=extra, heal=heal)
    first = failed[0]
    return Verdict(
        passed=False,
        category=Category.PRODUCT_BUG,
        confidence=Confidence.MEDIUM,
        reasons=tuple(check.message for check in failed),
        suggestions=extra,
        asserts=asserts,
        key=FailureKey(Category.PRODUCT_BUG, f"assert_{first.kind}", f"assert-{first.index}"),
        heal=heal,
    )


def _classify_failure(case: _Case, test: TestDefinition, known_screens: frozenset[str]) -> Verdict:
    failure, kind, step_id = case.failure, case.failure.kind, case.where
    data = failure.data
    screen = show(failure.screen) if failure.screen is not None else show_none()

    if kind in _ENVIRONMENT_KINDS:
        if kind is FailureKind.PROBE_NOT_READY:
            reason = t(Msg.REASON_PROBE_NOT_READY)
        elif kind is FailureKind.PROBE_VERSION:
            reason = t(Msg.REASON_PROBE_VERSION, version=show(data.get("protocol_version")))
        else:
            reason = t(
                Msg.REASON_ENVIRONMENT, phase=phase_label(failure.phase), detail=failure.detail
            )
        return _simple(case, Category.ENVIRONMENT, None, reason)
    if kind is FailureKind.FIXTURE_FAILED:
        reason = t(
            Msg.REASON_FIXTURE_FAILED,
            index=show(data.get("index")),
            command=show(data.get("command")),
            detail=failure.detail,
        )
        return _simple(
            case, Category.TEST_BROKEN, Confidence.MEDIUM, reason, t(Msg.SUGGEST_FIX_FIXTURE)
        )
    if kind is FailureKind.TARGET_AMBIGUOUS:
        matches = data.get("matches")
        count = matches.get("count") if isinstance(matches, dict) else None
        reason = t(Msg.REASON_TARGET_AMBIGUOUS, step=step_id, intent=case.intent, count=show(count))
        suggestion = t(Msg.SUGGEST_FIX_TARGET, step=step_id)
        return _simple(case, Category.TEST_BROKEN, Confidence.MEDIUM, reason, suggestion)
    if kind is FailureKind.TARGET_NOT_FOUND:
        return _target_not_found(case, test, screen)
    if kind is FailureKind.TARGET_BLOCKED:
        blocker = show(data.get("blocked_by"))
        reason = t(Msg.REASON_TARGET_BLOCKED, step=step_id, intent=case.intent, blocker=blocker)
        suggestion = t(Msg.SUGGEST_DEFINE_INTERRUPT, blocker=blocker)
        return _simple(case, Category.TEST_BROKEN, Confidence.MEDIUM, reason, suggestion)
    if kind is FailureKind.INTERRUPT_NOT_ALLOWED:
        interrupt = show(data.get("interrupt"))
        reason = t(
            Msg.REASON_INTERRUPT_NOT_ALLOWED, step=step_id, intent=case.intent, interrupt=interrupt
        )
        suggestion = t(Msg.SUGGEST_ALLOW_INTERRUPT, interrupt=interrupt)
        return _simple(case, Category.TEST_BROKEN, Confidence.MEDIUM, reason, suggestion)
    if kind is FailureKind.INTERRUPT_NOT_DISMISSED:
        interrupt = show(data.get("interrupt"))
        reason = t(
            Msg.REASON_INTERRUPT_NOT_DISMISSED,
            step=step_id,
            intent=case.intent,
            interrupt=interrupt,
        )
        return _simple(case, Category.NEEDS_REVIEW, None, reason)
    if kind is FailureKind.TOO_MANY_INTERRUPTS:
        interrupts = data.get("interrupts")
        count = len(interrupts) if isinstance(interrupts, list) else 0
        reason = t(Msg.REASON_TOO_MANY_INTERRUPTS, step=step_id, intent=case.intent, count=count)
        return _simple(case, Category.NEEDS_REVIEW, None, reason)
    if kind is FailureKind.TOTAL_TIMEOUT:
        reason = t(Msg.REASON_TOTAL_TIMEOUT, step=step_id, intent=case.intent)
        return _simple(case, Category.NEEDS_REVIEW, None, reason)
    if kind is FailureKind.EXPECT_NOT_MET:
        return _expect_not_met(case, known_screens)
    raise ValueError(f"no rule for failure kind {kind}")  # APP_CRASHED is decided earlier


def _target_not_found(case: _Case, test: TestDefinition, screen: str) -> Verdict:
    """6.3: a missing target on the expected screen points at the test, not the game."""
    expected = _screen_expected_before(test, case.where)
    step, intent = case.where, case.intent
    if expected is not None and case.failure.screen == expected:
        reason = t(Msg.REASON_TARGET_NOT_FOUND_SAME_SCREEN, step=step, intent=intent, screen=screen)
        suggestion = t(Msg.SUGGEST_FIX_TARGET, step=step)
        return _simple(case, Category.TEST_BROKEN, Confidence.MEDIUM, reason, suggestion)
    if expected is not None:
        reason = t(
            Msg.REASON_TARGET_NOT_FOUND_OTHER_SCREEN,
            step=step,
            intent=intent,
            expected=expected,
            screen=screen,
        )
        return _simple(case, Category.NEEDS_REVIEW, None, reason, both=True)
    reason = t(Msg.REASON_TARGET_NOT_FOUND, step=step, intent=intent, screen=screen)
    return _simple(case, Category.NEEDS_REVIEW, None, reason)


def _expect_not_met(case: _Case, known_screens: frozenset[str]) -> Verdict:
    """B7 and Q2: an unchanged screen after a tap that found its target is a bug candidate."""
    unmet = [str(part) for part in _list(case.failure.data.get("unmet"))]
    step, intent, result = case.where, case.intent, case.result
    expected = _expected_text(case.step, unmet)
    before = result.screen_before if result is not None else None
    after = result.screen_after if result is not None else case.failure.screen
    top = _top_strategy(case.step)
    used = result.strategy if result is not None else None
    shown_after = after if after is not None else show_none()

    if unmet == ["state"]:
        reason = t(Msg.REASON_EXPECT_STATE, step=step, intent=intent)
        return _simple(case, Category.PRODUCT_BUG, Confidence.MEDIUM, reason)
    if top is not None and used == top and before == after:
        reason = t(
            Msg.REASON_EXPECT_UNCHANGED,
            step=step,
            intent=intent,
            screen=shown_after,
            expected=expected,
        )
        return _simple(case, Category.PRODUCT_BUG, Confidence.MEDIUM, reason)
    if top is not None and used is not None and used != top:
        reason = t(
            Msg.REASON_EXPECT_LOWER_STRATEGY,
            step=step,
            intent=intent,
            strategy=used.value,
            expected=expected,
        )
        return _simple(case, Category.NEEDS_REVIEW, None, reason)
    if after is not None and after != before:
        message = (
            Msg.REASON_EXPECT_MOVED_KNOWN
            if after in known_screens
            else Msg.REASON_EXPECT_MOVED_UNKNOWN
        )
        reason = t(message, step=step, intent=intent, screen=after, expected=expected)
        return _simple(case, Category.NEEDS_REVIEW, None, reason, both=True)
    reason = t(
        Msg.REASON_EXPECT_NOT_MET, step=step, intent=intent, expected=expected, screen=shown_after
    )
    return _simple(case, Category.NEEDS_REVIEW, None, reason)


# --- helpers ----------------------------------------------------------------------------


def _case(test: TestDefinition, result: ExecutionResult, failure: Failure) -> _Case:
    steps = {step.id: step for step in test.steps}
    step = steps.get(failure.step_id) if failure.step_id is not None else None
    step_result = next((s for s in result.steps if s.step_id == failure.step_id), None)
    where = failure.step_id or failure.phase.value
    return _Case(failure, step, step_result, step.intent if step else "", where)


def _simple(
    case: _Case,
    category: Category,
    confidence: Confidence | None,
    reason: str,
    suggestion: str | None = None,
    *,
    both: bool = False,
) -> Verdict:
    reasons = (reason, t(Msg.REASON_BOTH_HYPOTHESES)) if both else (reason,)
    suggestions = (suggestion,) if suggestion is not None else ()
    key = FailureKey(category, case.failure.kind.value, case.where)
    return Verdict(False, category, confidence, reasons, suggestions, key=key)


def _failed(
    category: Category,
    confidence: Confidence,
    reasons: tuple[str, ...],
    suggestions: tuple[str, ...],
    kind: str,
    where: str,
    heal: tuple[HealCandidate, ...],
    extra: tuple[str, ...],
) -> Verdict:
    key = FailureKey(category, kind, where)
    return Verdict(False, category, confidence, reasons, suggestions + extra, key=key, heal=heal)


def _crash_log(logs: Sequence[RunLog], project_ignore: Sequence[str]) -> RunLog | None:
    return next(
        (
            log
            for log in logs
            if log.entry.source in CRASH_SOURCES and not ignored(log.entry.message, project_ignore)
        ),
        None,
    )


def _screen_expected_before(test: TestDefinition, step_id: str) -> str | None:
    """The screen the previous steps said the game would show when ``step_id`` starts."""
    expected = None
    for step in test.steps:
        if step.id == step_id:
            return expected
        if step.expect is not None and step.expect.screen is not None:
            expected = step.expect.screen
    return None


def _top_strategy(step: Step | None) -> Strategy | None:
    if step is None or step.target is None:
        return None
    if step.target.ui is not None:
        return Strategy.UI
    return Strategy.TEXT if step.target.text is not None else None


def _expected_text(step: Step | None, unmet: list[str]) -> str:
    separator = t(Msg.LIST_SEPARATOR)
    expect = step.expect if step is not None else None
    if expect is None:
        return separator.join(unmet)
    parts = {
        "screen": expect.screen,
        "ui": expect.ui,
        "text": t(Msg.QUOTED, text=expect.text) if expect.text is not None else None,
        "state": expect.state.path if expect.state is not None else None,
    }
    return separator.join(str(parts[name]) for name in unmet if parts.get(name) is not None)


def _heal_suggestion(candidate: HealCandidate) -> str:
    return t(
        Msg.SUGGEST_HEAL,
        step=candidate.step_id,
        suggested=candidate.suggested_ui or "",
        used=candidate.used.value,
    )


def _list(value: object) -> list[object]:
    return list(value) if isinstance(value, list) else []


def show_none() -> str:
    return t(Msg.VALUE_NONE)
