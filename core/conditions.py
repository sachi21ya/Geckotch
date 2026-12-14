"""State conditions and UI text comparison, shared by the executor and the verifier (B2, B6)."""

from __future__ import annotations

import math
import unicodedata
from enum import Enum
from typing import TypeGuard

from core.model import JsonValue
from core.schema import StateCondition

_TOLERANCE = 1e-9


class Missing(Enum):
    """A state path the game did not report."""

    MISSING = "missing"


MISSING = Missing.MISSING

type Reading = JsonValue | Missing


def normalize_text(text: str) -> str:
    """NFKC-normalize and trim, so that full-width and half-width forms compare equal (B3)."""
    return unicodedata.normalize("NFKC", text).strip()


def is_number(value: object) -> TypeGuard[int | float]:
    return isinstance(value, int | float) and not isinstance(value, bool)


def same_value(left: Reading, right: Reading) -> bool:
    """Equality where true is not 1, and 900 equals 900.0."""
    if isinstance(left, bool) or isinstance(right, bool):
        return type(left) is type(right) and left == right
    if is_number(left) and is_number(right):
        return math.isclose(left, right, rel_tol=0, abs_tol=_TOLERANCE)
    return left == right


def condition_holds(
    condition: StateCondition, current: Reading, baseline: Reading = MISSING
) -> bool:
    """Whether ``current`` satisfies ``condition``.

    ``baseline`` is the earlier value that increased_by and decreased_by compare with;
    without a numeric baseline those operators never hold.
    """
    op, expected = condition.op, condition.value
    if op == "exists":
        return current is not MISSING
    if op == "equals":
        return current is not MISSING and same_value(current, expected)
    if op == "not_equals":
        return current is not MISSING and not same_value(current, expected)
    if not (is_number(current) and is_number(expected)):
        return False
    if op in ("increased_by", "decreased_by"):
        if not is_number(baseline):
            return False
        change = current - baseline if op == "increased_by" else baseline - current
        return math.isclose(change, expected, rel_tol=0, abs_tol=_TOLERANCE)
    comparisons = {
        "gt": current > expected,
        "gte": current >= expected,
        "lt": current < expected,
        "lte": current <= expected,
    }
    return comparisons[op]
