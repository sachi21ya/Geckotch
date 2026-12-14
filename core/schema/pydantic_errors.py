"""Translate pydantic validation errors into located Japanese issues."""

from __future__ import annotations

import difflib
import re
import types
from collections.abc import Mapping
from typing import Annotated, Union, get_args, get_origin

from pydantic import BaseModel, ValidationError
from pydantic_core import ErrorDetails

from core.i18n import Msg, t
from core.schema.issues import DefinitionIssue, Location, issue_at
from core.schema.yaml_source import YamlDocument, YamlValue

_MESSAGE_KEYS = frozenset(key.value for key in Msg)
_SIMPLE_MESSAGES: Mapping[str, Msg] = {
    "string_type": Msg.TYPE_STRING,
    "int_type": Msg.TYPE_INTEGER,
    "float_type": Msg.TYPE_NUMBER,
    "bool_type": Msg.TYPE_BOOL,
    "list_type": Msg.TYPE_LIST,
    "dict_type": Msg.TYPE_MAPPING,
    "model_type": Msg.TYPE_MAPPING,
    "model_attributes_type": Msg.TYPE_MAPPING,
    "finite_number": Msg.NUMBER_FINITE,
    "string_too_short": Msg.STRING_EMPTY,
}


def translate_validation_error(
    error: ValidationError, document: YamlDocument, model: type[BaseModel], source: str
) -> list[DefinitionIssue]:
    grouped: dict[Location, list[ErrorDetails]] = {}
    for detail in error.errors(include_url=False):
        grouped.setdefault(_location(detail, document.data), []).append(detail)

    issues: list[DefinitionIssue] = []
    for location, details in grouped.items():
        if len(details) > 1 and all(_is_type_error(detail) for detail in details):
            messages = [t(Msg.TYPE_SCALAR)]  # every member of a scalar union rejected the value
        else:
            messages = [_message(detail, location, model) for detail in details]
        prefer_key = details[0]["type"] == "extra_forbidden"
        position = document.position_of(location, prefer_key=prefer_key)
        issues.extend(issue_at(source, position, location, message) for message in messages)
    return issues


def _is_type_error(detail: ErrorDetails) -> bool:
    return detail["type"].endswith("_type") or detail["type"] == "none_required"


def _location(detail: ErrorDetails, data: YamlValue) -> Location:
    location: Location = tuple(detail["loc"])
    if detail["type"] == "missing":
        return location
    # Drop the union-member labels pydantic appends (e.g. "int", "str") after real keys.
    location = _existing_prefix(location, data)
    at = (detail.get("ctx") or {}).get("at")
    return (*location, *at) if isinstance(at, tuple) else location


def _existing_prefix(location: Location, data: YamlValue) -> Location:
    current = data
    for index, part in enumerate(location):
        found, current = _child(current, part)
        if not found:
            return location[:index]
    return location


def _child(value: YamlValue, key: str | int) -> tuple[bool, YamlValue]:
    if isinstance(value, dict) and isinstance(key, str) and key in value:
        return True, value[key]
    if isinstance(value, list) and isinstance(key, int) and 0 <= key < len(value):
        return True, value[key]
    return False, None


def _message(detail: ErrorDetails, location: Location, model: type[BaseModel]) -> str:
    kind = detail["type"]
    context = detail.get("ctx") or {}
    if kind in _MESSAGE_KEYS:
        return t(Msg(kind), **{name: value for name, value in context.items() if name != "at"})
    if kind == "missing":
        return t(Msg.FIELD_MISSING, field=location[-1])
    if kind == "extra_forbidden":
        name = str(location[-1])
        placed = placement(model, name)
        if placed is not None:
            return placed
        close = difflib.get_close_matches(name, _allowed_keys(model, location[:-1]), n=1)
        if close:
            return t(Msg.FIELD_UNKNOWN_SUGGEST, field=name, suggestion=close[0])
        return t(Msg.FIELD_UNKNOWN, field=name)
    if kind == "literal_error":
        expected = ", ".join(re.findall(r"'([^']*)'", str(context.get("expected", ""))))
        return t(Msg.VALUE_NOT_ALLOWED, value=detail["input"], expected=expected)
    if kind == "greater_than":
        return t(Msg.NUMBER_GREATER_THAN, limit=context["gt"])
    if kind == "greater_than_equal":
        return t(Msg.NUMBER_GREATER_EQUAL, limit=context["ge"])
    if kind == "too_short":
        return t(Msg.LIST_TOO_SHORT, min=context["min_length"])
    if kind in _SIMPLE_MESSAGES:
        return t(_SIMPLE_MESSAGES[kind])
    return t(Msg.VALUE_INVALID, detail=detail["msg"])


def placement(model: type[BaseModel], name: str) -> str | None:
    """One line saying under which keys ``name`` goes, when the file knows it somewhere else
    (rc13: ``explore:`` at the top of nightplay.yaml belongs under ``godot:``); None when it is
    known nowhere. The nearest place is named, keys joined with の."""
    places = _places(model, name)
    if not places:
        return None
    place = min(places, key=len)
    if not place:
        return t(Msg.FIELD_UNKNOWN_TOP, field=name)
    return t(
        Msg.FIELD_UNKNOWN_PLACE,
        field=name,
        place=t(Msg.FIELD_PLACE_JOIN).join(f"{key}:" for key in place),
    )


def _places(model: type[BaseModel], name: str, depth: int = 4) -> list[tuple[str, ...]]:
    """The paths of the mappings (models, not lists) under ``model`` that take ``name``."""
    found: list[tuple[str, ...]] = []
    queue: list[tuple[type[BaseModel], tuple[str, ...]]] = [(model, ())]
    seen: set[type[BaseModel]] = set()
    while queue:
        current, path = queue.pop(0)
        if current in seen or len(path) > depth:
            continue
        seen.add(current)
        fields = {info.alias or key: info for key, info in current.model_fields.items()}
        if name in fields:
            found.append(path)
        for key, info in fields.items():
            inner = _as_model(info.annotation)
            if inner is not None:
                queue.append((inner, (*path, key)))
    return found


def _allowed_keys(model: type[BaseModel], location: Location) -> list[str]:
    """Return the keys accepted at ``location`` by walking the model's field types."""
    annotation: object = model
    for part in location:
        if isinstance(part, int):
            annotation = _list_item(annotation)
            continue
        current = _as_model(annotation)
        if current is None:
            return []
        fields = {info.alias or name: info for name, info in current.model_fields.items()}
        if part not in fields:
            return []
        annotation = fields[part].annotation
    current = _as_model(annotation)
    if current is None:
        return []
    return [info.alias or name for name, info in current.model_fields.items()]


def _strip(annotation: object) -> object:
    """Remove Annotated[...] and Optional[...] wrappers."""
    while True:
        origin = get_origin(annotation)
        if origin is Annotated:
            annotation = get_args(annotation)[0]
            continue
        if origin in (Union, types.UnionType):
            members = [member for member in get_args(annotation) if member is not type(None)]
            if len(members) == 1:
                annotation = members[0]
                continue
        return annotation


def _as_model(annotation: object) -> type[BaseModel] | None:
    stripped = _strip(annotation)
    if isinstance(stripped, type) and issubclass(stripped, BaseModel):
        return stripped
    return None


def _list_item(annotation: object) -> object:
    stripped = _strip(annotation)
    return get_args(stripped)[0] if get_origin(stripped) is list else None
