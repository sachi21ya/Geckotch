"""Syntax of UI paths such as "Shop/ItemList/Item[sku=potion_s]" (B3).

A path is a list of segments separated by "/". Each segment is a node name followed by
optional "[key=value]" attribute filters. How a path is matched against a UI tree is
the executor's business (T0-6, ADR-0003).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from core.i18n import Msg

_ATTRIBUTE_KEY = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


@dataclass(frozen=True)
class UiPathSegment:
    name: str
    attributes: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class UiPath:
    segments: tuple[UiPathSegment, ...]


class UiPathSyntaxError(ValueError):
    def __init__(self, reason: Msg, column: int) -> None:
        super().__init__(f"{reason.value} at column {column}")
        self.reason = reason
        self.column = column  # 1-based character position in the path


def parse_ui_path(text: str) -> UiPath:
    if not text:
        raise UiPathSyntaxError(Msg.UI_PATH_EMPTY, 1)
    segments: list[UiPathSegment] = []
    position = 0
    while True:
        segment, position = _parse_segment(text, position)
        segments.append(segment)
        if position == len(text):
            return UiPath(tuple(segments))
        position += 1  # skip "/"
        if position == len(text):
            raise UiPathSyntaxError(Msg.UI_PATH_EMPTY_SEGMENT, position)


def _parse_segment(text: str, start: int) -> tuple[UiPathSegment, int]:
    position = start
    while position < len(text) and text[position] not in "/[]":
        position += 1
    name = text[start:position]
    if not name:
        at_bracket = position < len(text) and text[position] == "]"
        reason = Msg.UI_PATH_UNEXPECTED_BRACKET if at_bracket else Msg.UI_PATH_EMPTY_SEGMENT
        raise UiPathSyntaxError(reason, start + 1)

    attributes: list[tuple[str, str]] = []
    while position < len(text) and text[position] != "/":
        character = text[position]
        if character == "]":
            raise UiPathSyntaxError(Msg.UI_PATH_UNEXPECTED_BRACKET, position + 1)
        if character != "[":
            raise UiPathSyntaxError(Msg.UI_PATH_AFTER_PREDICATE, position + 1)
        close = text.find("]", position)
        body = text[position + 1 : close]
        if close == -1 or "[" in body:
            raise UiPathSyntaxError(Msg.UI_PATH_UNCLOSED_BRACKET, position + 1)
        key, separator, value = body.partition("=")
        if not (key and separator and value):
            raise UiPathSyntaxError(Msg.UI_PATH_PREDICATE_FORMAT, position + 1)
        if _ATTRIBUTE_KEY.fullmatch(key) is None:
            raise UiPathSyntaxError(Msg.UI_PATH_PREDICATE_KEY, position + 2)
        attributes.append((key, value))
        position = close + 1
    return UiPathSegment(name, tuple(attributes)), position
