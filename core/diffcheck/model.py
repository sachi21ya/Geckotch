"""The writer's last line and D's report, as pydantic models (CLAUDE.md: an LLM's output is
checked by pydantic before it is used).

``claude -p --output-format stream-json`` ends with one ``{"type": "result", ...}`` line: its
cost and whether it ended in an error are taken from there. A line of another shape is no
result (the report then says the cost is not known). The tests the writer wrote are its other
output: the gate checks them (apps/cli/write_gate.py)."""

from __future__ import annotations

import json
from collections.abc import Iterable
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

Verdict = Literal["changed", "same", "undecided", "base_did_not_run", "gate_failed", "no_tests"]
# why the judge's "not found" is no "same" (review rc19d J)
Undecided = Literal["after_not_run", "short_runs", "none_defined"]


class WriterResult(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    type: Literal["result"]
    subtype: str = ""
    is_error: bool = False
    cost_usd: float | None = Field(default=None, alias="total_cost_usd", ge=0)
    turns: int | None = Field(default=None, alias="num_turns", ge=0)
    message: str = Field(default="", alias="result")  # what it said last ("Not logged in ...")


def writer_result(lines: Iterable[str]) -> WriterResult | None:
    """The last result line of a writer's transcript that has the result's shape."""
    found = None
    for line in lines:
        try:
            data = json.loads(line)
        except ValueError:
            continue
        if not isinstance(data, dict) or data.get("type") != "result":
            continue
        try:
            found = WriterResult.model_validate(data)
        except ValidationError:
            found = None
    return found


class ShortRunModel(BaseModel):
    run: str
    defined: int
    reported: int


class LostRunModel(BaseModel):
    """A run of the version before that did not run its tests to the end (ADR-0142 addendum 3)."""

    run: str  # before-1, before-2
    cause: Literal["ended", "timed_out"]  # it ended by itself having said nothing, or was stopped


class NewErrorModel(BaseModel):
    text: str
    runs: int


class DiffReport(BaseModel):
    """What ``nightplay diff`` found, kept beside its table (report.json)."""

    format: Literal["nightplay/diff@1"] = "nightplay/diff@1"
    before: str
    after: str
    before_commit: str
    after_commit: str
    verdict: Verdict
    undecided: list[Undecided] = []
    files: list[str]  # the test files the writer wrote
    defined: int  # test functions in them
    cost_usd: float | None
    writer_minutes: float
    writer_timed_out: bool
    writer_error: str | None = None  # it ended in an error: what it said, or how it ended
    judge: dict[str, object] | None  # observe's judgement (apps/cli/observe.py), as it is
    after_runs: int
    short_runs: list[ShortRunModel]
    base_lost: list[LostRunModel] = []
    new_errors: list[NewErrorModel]
