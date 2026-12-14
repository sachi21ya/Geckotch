"""Turn results and verdicts into JSON for the run folder (B9) and the report (T0-8)."""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Mapping
from datetime import datetime
from enum import Enum

from core.model import JsonValue


def to_jsonable(value: object) -> JsonValue:
    """Dataclasses become objects, enums their values, datetimes ISO 8601 text."""
    if isinstance(value, Enum):
        return to_jsonable(value.value)
    if value is None or isinstance(value, bool | int | float | str):
        return value
    if isinstance(value, datetime):
        return value.isoformat()
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {
            field.name: to_jsonable(getattr(value, field.name))
            for field in dataclasses.fields(value)
        }
    if isinstance(value, Mapping):
        return {str(key): to_jsonable(item) for key, item in value.items()}
    if isinstance(value, list | tuple | set | frozenset):
        return [to_jsonable(item) for item in value]
    raise TypeError(f"cannot store a {type(value).__name__} as JSON")


def dumps(value: object) -> bytes:
    return json.dumps(to_jsonable(value), ensure_ascii=False, indent=2).encode("utf-8")
