"""C# lines without their comments, for the gate's paths check on Unity (ADR-0161 addendum 18).

``//`` to the end of the line and ``/* ... */`` (over lines too) are taken out; strings and
characters are kept as they are, and a ``//`` or ``/*`` inside one starts no comment: regular
strings (``"..."``, ``\\`` escapes), verbatim ones (``@"..."``, ``""`` for a quote, over lines),
interpolated ones (``$"..."``, ``$@"..."``; their ``{...}`` holes are code, strings in them
too), raw ones (three quotes) and characters (``'"'``). One list item per line of the text, so
line numbers stay.
"""

from __future__ import annotations

from dataclasses import dataclass

_RAW = '"""'


@dataclass
class _String:
    verbatim: bool  # @"...": "" for a quote, over lines
    interpolated: bool  # $"...": {holes} of code
    raw: bool = False


@dataclass
class _Hole:
    depth: int = 0  # braces opened inside the hole


def code_lines(text: str) -> list[str]:
    lines: list[str] = []
    stack: list[_String | _Hole] = []  # what is open around the reader; empty: plain code
    block = False
    for line in text.splitlines():
        kept: list[str] = []
        i = 0
        while i < len(line):
            top = stack[-1] if stack else None
            if block:
                end = line.find("*/", i)
                if end < 0:
                    break
                i, block = end + 2, False
            elif isinstance(top, _String):
                i = _in_string(line, i, top, stack, kept)
            elif line.startswith("//", i):
                break
            elif line.startswith("/*", i):
                i, block = i + 2, True
            else:
                i = _in_code(line, i, top, stack, kept)
        while (
            stack and isinstance(stack[-1], _String) and not (stack[-1].verbatim or stack[-1].raw)
        ):
            stack.pop()  # a regular string does not go on to the next line
        lines.append("".join(kept))
    return lines


def _in_code(line: str, i: int, top: _String | _Hole | None, stack: list[_String | _Hole],
             kept: list[str]) -> int:  # fmt: skip
    """One step in code (at the top, or in a hole): the next index."""
    opened = _opens(line, i)
    if opened is not None:
        string, width = opened
        stack.append(string)
        kept.append(line[i : i + width])
        return i + width
    char = line[i]
    if char == "'":
        return _char(line, i, kept)
    if isinstance(top, _Hole) and char == "{":
        top.depth += 1
    elif isinstance(top, _Hole) and char == "}":
        if top.depth == 0:
            stack.pop()  # back in the interpolated string
        else:
            top.depth -= 1
    kept.append(char)
    return i + 1


def _in_string(line: str, i: int, top: _String, stack: list[_String | _Hole],
               kept: list[str]) -> int:  # fmt: skip
    """One step in a string: the next index."""
    if top.raw:
        if line.startswith(_RAW, i):
            stack.pop()
            kept.append(_RAW)
            return i + 3
    elif not top.verbatim and line[i] == "\\":
        kept.append(line[i : i + 2])
        return i + 2
    elif top.verbatim and line.startswith('""', i):
        kept.append('""')
        return i + 2
    elif line[i] == '"':
        stack.pop()
        kept.append('"')
        return i + 1
    if top.interpolated and not top.raw:
        if line.startswith("{{", i):
            kept.append("{{")
            return i + 2
        if line[i] == "{":
            stack.append(_Hole())
    kept.append(line[i])
    return i + 1


def _opens(line: str, i: int) -> tuple[_String, int] | None:
    """The string that starts at ``i`` and the width of its opening, or None."""
    if line.startswith(_RAW, i):
        return _String(verbatim=False, interpolated=False, raw=True), 3
    for prefix in ('$@"', '@$"', '@"', '$"', '"'):
        if line.startswith(prefix, i):
            return _String(verbatim="@" in prefix, interpolated="$" in prefix), len(prefix)
    return None


def _char(line: str, i: int, kept: list[str]) -> int:
    """A character literal from ``i`` (``'a'``, ``'\\''``, ``'"'``): the index after it."""
    end = i + 1
    end += 2 if line.startswith("\\", end) else 1
    while end < len(line) and line[end] != "'":
        end += 1  # \u0041 and the like
    kept.append(line[i : end + 1])
    return end + 1
