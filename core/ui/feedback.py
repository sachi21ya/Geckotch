"""The feedback a person gives on one check, from the ``nightplay ui`` page (ADR-0092). Pure.

A mark per changed value (a real bug, an intended change, cannot tell), how useful the report
was (1-5), and one remark. Two answers that count (the strategy role, PM 11/27): whether the
check showed a change the person did not know of and what they did (fixed, checked, left it,
there was none), and the date they will check a commit next (may be empty).
What the page sends is read with pydantic: anything else is refused.
What is exported for the person to send keeps the value names, the triage's answers and the
marks, never the values themselves, the game's code or its paths.
"""

from __future__ import annotations

import json
from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from core.ui.checks import Check, ValueRow

SCHEMA = "nightplay/feedback@1"
EXPORT_SCHEMA = "nightplay/feedback-export@1"
MAX_REMARK = 1000
MAX_MARKS = 2000


class FeedbackError(Exception):
    """What the page sent is not feedback."""


class Mark(StrEnum):
    BUG = "bug"  # a real bug
    INTENDED = "intended"  # an intended change
    UNKNOWN = "unknown"  # cannot tell


class Acted(StrEnum):
    """Was there a change you did not know of, and what did you do?"""

    FIXED = "fixed"
    CHECKED = "checked"
    LEFT = "left"  # left it as it is
    NONE = "none"  # there was no change I did not know of


def _date(text: str) -> str:
    """ "" or a real date as YYYY-MM-DD."""
    if text:
        datetime.strptime(text, "%Y-%m-%d")  # ValueError for anything else
    return text


class _Sent(BaseModel):
    """What the page sends."""

    model_config = ConfigDict(extra="forbid")

    marks: dict[str, Mark] = Field(default_factory=dict, max_length=MAX_MARKS)
    useful: int | None = Field(default=None, ge=1, le=5)
    remark: str = Field(default="", max_length=MAX_REMARK)
    acted: Acted | None = None
    next_check: str = Field(default="", max_length=10)

    @field_validator("next_check")
    @classmethod
    def _is_date(cls, value: str) -> str:
        return _date(value)


class Feedback(BaseModel):
    """What is kept in nightplay\\feedback\\<stamp>.json."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    schema_: str = Field(default=SCHEMA, alias="schema")
    stamp: str
    marks: dict[str, Mark] = Field(default_factory=dict)
    useful: int | None = None
    remark: str = ""
    acted: Acted | None = None
    next_check: str = ""
    updated_at: str = ""

    def to_text(self) -> str:
        return self.model_dump_json(by_alias=True, indent=2) + "\n"


def value_id(value: ValueRow) -> str:
    """The key a mark is kept under: the branch, the run and the value's name."""
    return f"{value.branch}|{value.run}|{value.key}"


def parse_feedback(text: str, *, stamp: str, now: datetime | None = None) -> Feedback:
    try:
        sent = _Sent.model_validate(json.loads(text))
    except (ValueError, ValidationError) as error:
        raise FeedbackError(str(error).splitlines()[0]) from error
    at = now.isoformat(timespec="seconds") if now is not None else ""  # the caller's clock
    return Feedback(stamp=stamp, marks=sent.marks, useful=sent.useful, remark=sent.remark,
                    acted=sent.acted, next_check=sent.next_check, updated_at=at)  # fmt: skip


def read_feedback(text: str) -> Feedback:
    try:
        return Feedback.model_validate_json(text)
    except ValidationError as error:
        raise FeedbackError(str(error).splitlines()[0]) from error


def exported(check: Check, feedback: Feedback) -> dict[str, object]:
    """One check's feedback as it is sent: names, answers and marks, no values."""
    values = [
        {"branch": value.branch, "run": value.run, "key": value.key,
         "answer": value.answer.value,
         "mark": (m.value if (m := feedback.marks.get(value_id(value))) else None),
         # how many of the reruns showed it again: counts only, never a value (ADR-0119)
         **({"seen": value.seen, "reruns": value.reruns} if value.reruns else {})}
        for value in check.values
    ]  # fmt: skip
    return {
        "schema": EXPORT_SCHEMA,
        "stamp": check.stamp,
        "at": check.at,
        "base": check.base,
        "head": check.head,
        "branches": check.branches,
        "changed": check.changed,
        "values": values,
        "useful": feedback.useful,
        "remark": feedback.remark,
        "acted": feedback.acted.value if feedback.acted is not None else None,
        "next_check": feedback.next_check,
        "updated_at": feedback.updated_at,
    }
