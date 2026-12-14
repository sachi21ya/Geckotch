"""Verdicts on test runs: categories, confidence and the evidence behind them (spec 5.3, 6.3)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum

from core.i18n import Msg, t
from core.model import HealCandidate, JsonValue


class Category(StrEnum):
    PRODUCT_BUG = "product_bug"
    TEST_BROKEN = "test_broken"
    ENVIRONMENT = "environment"
    FLAKY = "flaky"
    NEEDS_REVIEW = "needs_review"

    @property
    def label(self) -> str:
        return t(_CATEGORY_LABELS[self])


class Confidence(StrEnum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"

    @property
    def label(self) -> str:
        return t(_CONFIDENCE_LABELS[self])


_CATEGORY_LABELS = {
    Category.PRODUCT_BUG: Msg.CATEGORY_PRODUCT_BUG,
    Category.TEST_BROKEN: Msg.CATEGORY_TEST_BROKEN,
    Category.ENVIRONMENT: Msg.CATEGORY_ENVIRONMENT,
    Category.FLAKY: Msg.CATEGORY_FLAKY,
    Category.NEEDS_REVIEW: Msg.CATEGORY_NEEDS_REVIEW,
}
_CONFIDENCE_LABELS = {
    Confidence.HIGH: Msg.CONFIDENCE_HIGH,
    Confidence.MEDIUM: Msg.CONFIDENCE_MEDIUM,
    Confidence.LOW: Msg.CONFIDENCE_LOW,
}


@dataclass(frozen=True)
class AssertResult:
    index: int  # 1-based, as people count them in the definition
    kind: str  # "state" or "log"
    passed: bool
    message: str = ""  # Japanese explanation when it failed
    data: Mapping[str, JsonValue] = field(default_factory=dict)


@dataclass(frozen=True)
class FailureKey:
    """What "the same failure" means when comparing attempts (B8)."""

    category: Category
    kind: str  # a FailureKind value, or "assert_state", "assert_log", "uncaught"
    where: str  # a step id, "assert-N", or a phase


@dataclass(frozen=True)
class Verdict:
    """The verdict on one attempt of one test."""

    passed: bool
    category: Category | None = None
    confidence: Confidence | None = None
    reasons: tuple[str, ...] = ()  # Japanese, quoting the evidence (F5)
    suggestions: tuple[str, ...] = ()  # Japanese, what a person could do next
    asserts: tuple[AssertResult, ...] = ()
    key: FailureKey | None = None
    heal: tuple[HealCandidate, ...] = ()  # steps that passed only through a lower strategy


class Status(StrEnum):
    PASSED = "passed"
    FAILED = "failed"
    FLAKY = "flaky"


@dataclass(frozen=True)
class TestOutcome:
    """The final word on a test after retries (B8)."""

    __test__ = False  # not a pytest test class

    status: Status
    category: Category | None
    confidence: Confidence | None
    reasons: tuple[str, ...]
    suggestions: tuple[str, ...]
    attempts: tuple[Verdict, ...]
