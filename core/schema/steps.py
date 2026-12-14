"""Steps, targets and conditions shared by test and interrupt definitions (spec 5.1, B2-B5)."""

from __future__ import annotations

from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, model_validator

from core.i18n import Msg
from core.schema.fields import (
    Identifier,
    NonEmptyStr,
    Scalar,
    StatePath,
    UiPathText,
    definition_error,
)


class DefinitionModel(BaseModel):
    """Base of every definition model: strict types, no unknown keys, immutable."""

    model_config = ConfigDict(strict=True, extra="forbid", frozen=True, hide_input_in_errors=True)


StateOp = Literal[
    "equals", "not_equals", "increased_by", "decreased_by", "gt", "gte", "lt", "lte", "exists"
]
_NUMERIC_OPS = frozenset({"increased_by", "decreased_by", "gt", "gte", "lt", "lte"})


class StateCondition(DefinitionModel):
    """A condition on a game state value, used by both expect and asserts (B6)."""

    path: StatePath
    op: StateOp
    value: Scalar = None

    @model_validator(mode="after")
    def _check_value(self) -> Self:
        has_value = "value" in self.model_fields_set
        if self.op == "exists":
            if has_value:
                raise definition_error(Msg.STATE_VALUE_NOT_ALLOWED, at=("value",))
        elif not has_value:
            raise definition_error(Msg.STATE_VALUE_REQUIRED, op=self.op)
        elif self.op in _NUMERIC_OPS and (
            isinstance(self.value, bool) or not isinstance(self.value, int | float)
        ):
            raise definition_error(Msg.STATE_VALUE_NOT_NUMBER, at=("value",), op=self.op)
        return self


class Target(DefinitionModel):
    """Ways to find the element to operate, tried in this order (spec 5.2, B3).

    The last resort, asking an LLM with the step's intent, is not written here (Phase 2).
    """

    ui: UiPathText | None = None
    text: NonEmptyStr | None = None
    image: NonEmptyStr | None = None

    @model_validator(mode="after")
    def _check_not_empty(self) -> Self:
        if self.ui is None and self.text is None and self.image is None:
            raise definition_error(Msg.TARGET_EMPTY)
        return self


class Expect(DefinitionModel):
    """Conditions to wait for after a step; all of them must hold (B2)."""

    screen: NonEmptyStr | None = None
    ui: UiPathText | None = None
    text: NonEmptyStr | None = None
    state: StateCondition | None = None

    @model_validator(mode="after")
    def _check_not_empty(self) -> Self:
        if self.screen is None and self.ui is None and self.text is None and self.state is None:
            raise definition_error(Msg.EXPECT_EMPTY)
        return self


Action = Literal["tap", "input", "swipe", "back", "wait"]
Direction = Literal["up", "down", "left", "right"]

# action -> (fields the action needs, fields it may also have)
_ACTION_FIELDS: dict[str, tuple[frozenset[str], frozenset[str]]] = {
    "tap": (frozenset({"target"}), frozenset({"expect"})),
    "input": (frozenset({"target", "value"}), frozenset({"expect"})),
    "swipe": (frozenset({"direction"}), frozenset({"target", "expect"})),
    "back": (frozenset(), frozenset({"expect"})),
    "wait": (frozenset({"expect"}), frozenset()),
}
_ACTION_DEPENDENT_FIELDS = ("target", "value", "direction", "expect")


class Step(DefinitionModel):
    id: Identifier
    intent: NonEmptyStr
    action: Action
    target: Target | None = None
    value: str | None = None
    direction: Direction | None = None
    expect: Expect | None = None

    @model_validator(mode="after")
    def _check_fields_for_action(self) -> Self:
        required, optional = _ACTION_FIELDS[self.action]
        for name in _ACTION_DEPENDENT_FIELDS:
            present = getattr(self, name) is not None
            if name in required and not present:
                raise definition_error(Msg.STEP_FIELD_REQUIRED, action=self.action, field=name)
            if present and name not in required | optional:
                raise definition_error(
                    Msg.STEP_FIELD_NOT_ALLOWED, at=(name,), action=self.action, field=name
                )
        return self
