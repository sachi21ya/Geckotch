"""Constrained value types shared by the definition models, and the custom error helper."""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from typing import Annotated

from pydantic import AfterValidator, Field, StringConstraints
from pydantic_core import PydanticCustomError

from core.i18n import Msg, t
from core.schema.issues import Location
from core.schema.ui_path import UiPathSyntaxError, parse_ui_path

_IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
_STATE_PATH = re.compile(r"[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*")
_COMMAND = re.compile(r"[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)*")


def definition_error(message: Msg, *, at: Location = (), **params: object) -> PydanticCustomError:
    """Build a validation error whose type is a message key.

    ``at`` extends the error location, so a model-level check can point at one field.
    """
    return PydanticCustomError(message.value, message.value, {"at": at, **params})


def _matching(pattern: re.Pattern[str], message: Msg) -> Callable[[str], str]:
    def check(value: str) -> str:
        if pattern.fullmatch(value) is None:
            raise definition_error(message, value=value)
        return value

    return check


def _valid_regex(value: str) -> str:
    try:
        re.compile(value)
    except re.error as error:
        raise definition_error(Msg.REGEX_INVALID, pattern=value, detail=str(error)) from None
    return value


def _valid_ui_path(value: str) -> str:
    try:
        parse_ui_path(value)
    except UiPathSyntaxError as error:
        raise definition_error(
            Msg.UI_PATH_INVALID, path=value, column=error.column, reason=t(error.reason)
        ) from None
    return value


def check_unique(
    values: Sequence[str], message: Msg, at: Location, item_field: Location = ()
) -> None:
    """Raise ``message`` for the first value that repeats an earlier one.

    The error points at ``at[index]`` followed by ``item_field`` (e.g. a step's "id").
    """
    first_index: dict[str, int] = {}
    for index, value in enumerate(values):
        if value in first_index:
            location = (*at, index, *item_field)
            raise definition_error(message, at=location, value=value, first=first_index[value] + 1)
        first_index[value] = index


NonEmptyStr = Annotated[str, StringConstraints(min_length=1)]
Identifier = Annotated[str, AfterValidator(_matching(_IDENTIFIER, Msg.IDENTIFIER_INVALID))]
StatePath = Annotated[str, AfterValidator(_matching(_STATE_PATH, Msg.STATE_PATH_INVALID))]
CommandName = Annotated[str, AfterValidator(_matching(_COMMAND, Msg.COMMAND_INVALID))]
Regex = Annotated[str, AfterValidator(_valid_regex)]
UiPathText = Annotated[str, AfterValidator(_valid_ui_path)]
Seconds = Annotated[float, Field(gt=0, allow_inf_nan=False)]
Count = Annotated[int, Field(ge=0)]
Scalar = bool | int | float | str | None
