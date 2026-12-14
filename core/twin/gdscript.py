"""Reading GDScript text line by line: functions, lambdas, comments, strings, indents.

Shared by the function marks (ADR-0056) and the line marks (ADR-0057). Knows no game.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

FUNC = re.compile(r"^(\s*)(?:static\s+)?func\s+(\w+)")
LAMBDA = re.compile(r"\bfunc\s*\(")
TAB = 4


def code(line: str) -> str:
    """The line without its comment and with its strings emptied."""
    out = []
    quote = ""
    skip = False
    for c in line:
        if skip:
            skip = False
            continue
        if quote:
            if c == "\\":
                skip = True
            elif c == quote:
                quote = ""
                out.append(c)
            continue
        if c in "\"'":
            quote = c
            out.append(c)
        elif c == "#":
            break
        else:
            out.append(c)
    return "".join(out)


def counts(line: str) -> bool:
    stripped = line.strip()
    return bool(stripped) and not stripped.startswith("#")


def width(line: str) -> int:
    return len(line[: len(line) - len(line.lstrip(" \t"))].expandtabs(TAB))


def owners(lines: Sequence[str]) -> list[tuple[str | None, bool]]:
    """The function each line is in, and whether it is inside a lambda of that function."""
    out: list[tuple[str | None, bool]] = []
    current: tuple[str, int] | None = None
    lambda_width: int | None = None
    for line in lines:
        found = FUNC.match(line)
        indent = width(line)
        if found:
            current = (found[2], indent)
            lambda_width = None
            out.append((current[0], False))
            continue
        if current is not None and counts(line):
            if indent <= current[1]:
                current = None
                lambda_width = None
            elif lambda_width is not None and indent <= lambda_width:
                lambda_width = None
        if current is None or not counts(line):
            out.append((current[0] if current else None, lambda_width is not None))
            continue
        inside = lambda_width is not None
        if lambda_width is None and LAMBDA.search(code(line)):
            lambda_width = indent
        out.append((current[0], inside))
    return out
