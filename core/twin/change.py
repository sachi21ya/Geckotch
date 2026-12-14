"""What a change says it does, read from its diff (ADR-0025).

A twin run tells that the outcome changed, not whether the developer meant it. The one
place a change states its intent without anybody writing anything is the diff itself.
This module reads the diff as tokens, knowing nothing of the game, and sorts it:

- a *revalue*: a line whose only difference is a literal put in the place of a literal
  of the same kind (a number for a number, a text for a text). The developer wrote
  "this value is now X";
- *structural*: anything else that is more than a comment or a blank line: a new line,
  another operator or name, another indent, a file that came or went, a file that is
  not text or of a kind not read here;
- silent: comments, blank lines and notes for people.

A change made of revalues alone is a *declared* change: what it should do can be put
next to what the twin runs saw (core/twin/echo.py, core/twin/control.py). Being
declared explains nothing by itself: a wrong value is a revalue too.
"""

from __future__ import annotations

import csv
import difflib
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import PurePosixPath

from core.model import FileChange


class Literal(StrEnum):
    NUMBER = "number"
    TEXT = "text"


class ChangeKind(StrEnum):
    SILENT = "silent"  # nothing the game runs changed
    REVALUE = "revalue"  # literals replaced by literals, and nothing else
    STRUCTURAL = "structural"


@dataclass(frozen=True)
class Revalue:
    path: str
    line: int  # in the old file, from 1
    kind: Literal
    old: str  # a number as written; a text without its quotes
    new: str
    # Where the old literal is written in its line (characters); -1 when not known.
    start: int = -1
    end: int = -1


@dataclass(frozen=True)
class Change:
    revalues: tuple[Revalue, ...] = ()
    structural: tuple[str, ...] = ()  # where more than a literal changed: path[:line]

    @property
    def kind(self) -> ChangeKind:
        if self.structural:
            return ChangeKind.STRUCTURAL
        return ChangeKind.REVALUE if self.revalues else ChangeKind.SILENT

    @property
    def texts(self) -> tuple[tuple[str, str], ...]:
        return tuple((r.old, r.new) for r in self.revalues if r.kind is Literal.TEXT)

    @property
    def numbers(self) -> tuple[Revalue, ...]:
        return tuple(r for r in self.revalues if r.kind is Literal.NUMBER)

    @property
    def tuned(self) -> tuple[str, ...]:
        """What a change of numbers alone tuned, ``path:line old → new``; () for any other.

        A change whose every changed line only puts a number in another number's place
        is reported as a tuning, not as a suspected bug (ADR-0042).
        """
        if self.kind is not ChangeKind.REVALUE or self.texts:
            return ()
        return tuple(f"{r.path}:{r.line} {r.old} → {r.new}" for r in self.numbers)


# How a line comment starts, by the file's suffix. A suffix that is not here (and is
# not a table or a note) is a kind of file this module does not read.
_COMMENT = {
    ".gd": "#",
    ".py": "#",
    ".tscn": ";",
    ".tres": ";",
    ".godot": ";",
    ".cfg": ";",
    ".import": ";",
    ".gdshader": "//",
    ".gdshaderinc": "//",
    ".cs": "//",
    ".json": None,
    ".po": "#",
}
_TABLES = (".csv",)
_NOTES = (".md",)  # for people: the game does not run them

_TOKEN = re.compile(
    r"""
      (?P<text>"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')
    | (?P<number>0[xX][0-9a-fA-F_]+|\d[\d_]*(?:\.\d+)?(?:[eE][-+]?\d+)?)
    | (?P<word>[^\W\d]\w*)
    | (?P<space>\s+)
    | (?P<other>.)
    """,
    re.VERBOSE,
)
_NUMBER = re.compile(r"[-+]?(?:\d[\d_]*(?:\.\d+)?|\.\d+)(?:[eE][-+]?\d+)?")


@dataclass(frozen=True)
class _Token:
    kind: str  # "text", "number", "word", "other", "indent"
    text: str
    start: int
    end: int


def read_change(files: Iterable[FileChange]) -> Change:
    revalues: list[Revalue] = []
    structural: list[str] = []
    for file in files:
        suffix = PurePosixPath(file.path).suffix.lower()
        if suffix in _NOTES:
            continue
        readable = suffix in _COMMENT or suffix in _TABLES
        if file.binary or file.old is None or file.new is None or not readable:
            structural.append(file.path)
            continue
        found, broken = _read_file(file.path, suffix, file.old, file.new)
        revalues += found
        structural += [f"{file.path}:{line}" for line in broken]
    return Change(tuple(revalues), tuple(structural))


def _read_file(path: str, suffix: str, old: str, new: str) -> tuple[list[Revalue], list[int]]:
    """The revalues of one file, and the old lines where more than a literal changed."""
    before = _spoken(suffix, old)
    after = _spoken(suffix, new)
    revalues: list[Revalue] = []
    broken: list[int] = []
    matcher = difflib.SequenceMatcher(
        None, [said for _, _, said in before], [said for _, _, said in after], autojunk=False
    )
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        if tag == "replace" and i2 - i1 == j2 - j1:
            for (line, was, _), (_, now, _) in zip(before[i1:i2], after[j1:j2], strict=True):
                pair = _read_pair(path, suffix, line, was, now)
                if pair is None:
                    broken.append(line)
                else:
                    revalues += pair
            continue
        # Lines that say something came or went.
        broken.append(before[i1][0] if i1 < len(before) else len(old.splitlines()) + 1)
    return revalues, broken


def _spoken(suffix: str, text: str) -> list[tuple[int, str, object]]:
    """The lines that say something: (number from 1, the line, what it says).

    Comments and blank lines are left out before the two versions are lined up, so a
    comment that came or went never unpairs the lines around it.
    """
    out: list[tuple[int, str, object]] = []
    for number, line in enumerate(text.splitlines(), 1):
        if suffix in _TABLES:
            if line.strip():
                out.append((number, line, line))
            continue
        tokens = _tokens(line, _COMMENT[suffix])
        if tokens:
            out.append((number, line, tuple((token.kind, token.text) for token in tokens)))
    return out


def _read_pair(path: str, suffix: str, line: int, old: str, new: str) -> list[Revalue] | None:
    """The literals replaced between two versions of a line; None when more changed."""
    if suffix in _TABLES:
        return _read_row(path, line, old, new)
    before = _tokens(old, _COMMENT[suffix])
    after = _tokens(new, _COMMENT[suffix])
    if len(before) != len(after):
        return None
    out: list[Revalue] = []
    for a, b in zip(before, after, strict=True):
        if a.kind == b.kind and a.text == b.text:
            continue
        if a.kind != b.kind or a.kind not in ("text", "number"):
            return None
        if a.kind == "number":
            out.append(Revalue(path, line, Literal.NUMBER, a.text, b.text, a.start, a.end))
        else:
            out.append(Revalue(path, line, Literal.TEXT, _unquoted(a.text), _unquoted(b.text)))
    return out


_ESCAPE = re.compile(r"\\(.)")
_ESCAPED = {"n": "\n", "t": "\t", "r": "\r"}


def _unquoted(token: str) -> str:
    """A text as the game holds it: without its quotes and with its escapes resolved."""
    return _ESCAPE.sub(lambda match: _ESCAPED.get(match.group(1), match.group(1)), token[1:-1])


def _read_row(path: str, line: int, old: str, new: str) -> list[Revalue] | None:
    """A row of a table: the same key in the first cell, other cells replaced."""
    before = _cells(old)
    after = _cells(new)
    if before is None or after is None or len(before) != len(after) or before[:1] != after[:1]:
        return None
    out: list[Revalue] = []
    for a, b in zip(before, after, strict=True):
        if a == b:
            continue
        both_numbers = _NUMBER.fullmatch(a.strip()) and _NUMBER.fullmatch(b.strip())
        out.append(Revalue(path, line, Literal.NUMBER if both_numbers else Literal.TEXT, a, b))
    return out


def _cells(row: str) -> list[str] | None:
    try:
        rows = list(csv.reader([row], strict=True))
    except csv.Error:
        return None
    return rows[0] if len(rows) == 1 else None


def _tokens(line: str, comment: str | None) -> Sequence[_Token]:
    """The tokens of a line without its comment; the indent is a token of its own."""
    out: list[_Token] = []
    for match in _TOKEN.finditer(line):
        kind = match.lastgroup or "other"
        if kind == "other" and comment is not None and line.startswith(comment, match.start()):
            break
        if kind == "space":
            if match.start() == 0:
                out.append(_Token("indent", match.group(), 0, match.end()))
            continue
        out.append(_Token(kind, match.group(), match.start(), match.end()))
    if out and all(token.kind == "indent" for token in out):
        return []  # a blank line, or a comment alone: its indent says nothing
    return out
