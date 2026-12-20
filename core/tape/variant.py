"""Read the few Godot values an input event's stored properties hold (``var_to_bytes`` of a
Dictionary, base64 in the tape's ``p``): bool, int, float, String, Vector2, Vector2i. A value of
another type ends the reading; what was read before it is kept. Enough to know how far the
mouse moved (``relative``) without the game (a trial game 11/27: mouse look counts as play).
"""

from __future__ import annotations

import base64
import binascii
import struct
from typing import Any

FLAG_64 = 1 << 16
NIL, BOOL, INT, FLOAT, STRING, VECTOR2, VECTOR2I, DICTIONARY = 0, 1, 2, 3, 4, 5, 6, 27

Value = bool | int | float | str | tuple[float, float] | None


class _StopError(Exception):
    """A type this reader does not know, or the bytes ran out."""


def event_properties(data: str) -> dict[str, Value]:
    """The stored properties of one event, as far as they can be read ({} when none)."""
    try:
        raw = base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError):
        return {}
    out: dict[str, Value] = {}
    try:
        (kind,), at = _unpack("<I", raw, 0)
        if kind != DICTIONARY:
            return {}
        (count,), at = _unpack("<I", raw, at)
        for _ in range(count & 0x7FFFFFFF):
            key, at = _value(raw, at)
            value, at = _value(raw, at)
            if isinstance(key, str):
                out[key] = value
    except _StopError:
        pass
    return out


def _unpack(form: str, raw: bytes, at: int) -> tuple[tuple[Any, ...], int]:
    size = struct.calcsize(form)
    if at + size > len(raw):
        raise _StopError
    return struct.unpack_from(form, raw, at), at + size


def _value(raw: bytes, at: int) -> tuple[Value, int]:
    (word,), at = _unpack("<I", raw, at)
    kind, wide = word & 0xFFFF, bool(word & FLAG_64)
    if kind == NIL:
        return None, at
    if kind == BOOL:
        (got,), at = _unpack("<i", raw, at)
        return bool(got), at
    if kind == INT:
        (got,), at = _unpack("<q" if wide else "<i", raw, at)
        return int(got), at
    if kind == FLOAT:
        (got,), at = _unpack("<d" if wide else "<f", raw, at)
        return float(got), at
    if kind == STRING:
        (length,), at = _unpack("<I", raw, at)
        if at + length > len(raw):
            raise _StopError
        text = raw[at : at + length].decode("utf-8", errors="replace")
        return text, at + length + (-length % 4)
    if kind in (VECTOR2, VECTOR2I):
        form = "<ii" if kind == VECTOR2I else ("<dd" if wide else "<ff")
        (x, y), at = _unpack(form, raw, at)
        return (float(x), float(y)), at
    raise _StopError


__all__ = ["event_properties"]
