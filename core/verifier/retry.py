"""When to run a failed test again, and what the attempts add up to (B8, Q4, ADR-0005).

Environment failures are retried up to twice; any other failure once. A test that
passes after a non-environment failure is flaky. Two attempts failing the same way
confirm the failure; failing in different ways needs a person to look.
"""

from __future__ import annotations

from collections.abc import Sequence

from core.i18n import Msg, t
from core.verifier.model import Category, Confidence, Status, TestOutcome, Verdict

MAX_ENVIRONMENT_RETRIES = 2
MAX_OTHER_RETRIES = 1


def should_retry(attempts: Sequence[Verdict]) -> bool:
    last = attempts[-1]
    if last.passed:
        return False
    failures = [attempt for attempt in attempts if not attempt.passed]
    environment = sum(1 for attempt in failures if attempt.category is Category.ENVIRONMENT)
    if last.category is Category.ENVIRONMENT:
        return environment <= MAX_ENVIRONMENT_RETRIES
    return len(failures) - environment <= MAX_OTHER_RETRIES


def conclude(attempts: Sequence[Verdict]) -> TestOutcome:
    last = attempts[-1]
    failures = [attempt for attempt in attempts if not attempt.passed]
    real = [attempt for attempt in failures if attempt.category is not Category.ENVIRONMENT]

    if last.passed:
        if real:
            reason = t(Msg.REASON_FLAKY, attempt=len(attempts), first=_first_reason(real[0]))
            return _outcome(Status.FLAKY, Category.FLAKY, None, (reason,), last, attempts)
        reasons = (t(Msg.REASON_ENVIRONMENT_RETRIED, count=len(failures)),) if failures else ()
        return _outcome(Status.PASSED, None, None, reasons, last, attempts)

    if not real:
        return _outcome(Status.FAILED, Category.ENVIRONMENT, None, last.reasons, last, attempts)
    if len(real) == 1:
        # The retry ended in environment failures: the failure was never seen twice.
        only = real[0]
        unconfirmed = (*only.reasons, t(Msg.REASON_UNCONFIRMED))
        return _outcome(Status.FAILED, only.category, Confidence.LOW, unconfirmed, only, attempts)
    first, second = real[0], real[-1]
    if first.key == second.key:
        return _outcome(
            Status.FAILED, second.category, second.confidence, second.reasons, second, attempts
        )
    reason = t(
        Msg.REASON_DIFFERENT_FAILURES,
        first=_first_reason(first),
        attempt=attempts.index(second) + 1,
        second=_first_reason(second),
    )
    return _outcome(Status.FAILED, Category.NEEDS_REVIEW, None, (reason,), second, attempts)


def _outcome(
    status: Status,
    category: Category | None,
    confidence: Confidence | None,
    reasons: tuple[str, ...],
    source: Verdict,
    attempts: Sequence[Verdict],
) -> TestOutcome:
    return TestOutcome(status, category, confidence, reasons, source.suggestions, tuple(attempts))


def _first_reason(verdict: Verdict) -> str:
    return verdict.reasons[0] if verdict.reasons else ""
