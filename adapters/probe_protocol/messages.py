"""Shapes of probe protocol v1 responses, validated with pydantic (ADR-0009).

Unknown fields are ignored so that a newer SDK can add fields without breaking an
older runner (spec 7.1-5).
"""

from __future__ import annotations

from typing import Self

from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator


class _Message(BaseModel):
    model_config = ConfigDict(strict=True, extra="ignore", frozen=True)


class WireError(_Message):
    code: int
    message: str


class Envelope(_Message):
    """A JSON-RPC 2.0 style response: exactly one of ``result`` and ``error``."""

    result: JsonValue = None
    error: WireError | None = None

    @model_validator(mode="after")
    def _check_exactly_one(self) -> Self:
        has_result = "result" in self.model_fields_set
        has_error = "error" in self.model_fields_set
        if has_result and has_error:
            raise ValueError("both result and error are present")
        if not (has_result or has_error):
            raise ValueError("neither result nor error is present")
        return self


class WireBounds(_Message):
    x: float
    y: float
    width: float
    height: float


class WireNode(_Message):
    id: str
    name: str
    text: str | None
    attributes: dict[str, str]
    bounds: WireBounds | None
    visible: bool
    children: list[WireNode]


class HelloResult(_Message):
    protocol_version: int
    app_name: str
    app_version: str


class HitTestResult(_Message):
    path: list[str]


class StateResult(_Message):
    values: dict[str, JsonValue]


class WireCommand(_Message):
    name: str
    description: str = ""


class CommandListResult(_Message):
    commands: list[WireCommand]


class CommandRunResult(_Message):
    result: JsonValue = Field(default=None)


class EmptyResult(_Message):
    pass
