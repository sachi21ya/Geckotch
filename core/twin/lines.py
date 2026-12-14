"""Did the play pass the lines a branch changed? (ADR-0057)

ADR-0056 marks the entry of each changed function. A function's entry says little when the
changed line sits behind a condition inside it, so each changed line gets a mark of its own
too: one line that sets an engine meta, just before it. A line written over or added is
marked before itself, at its indent; a line inside brackets, a long string or after a
``\\`` shares the mark of the line its statement starts on. Lines only deleted are marked
where they were, at the indent the first of them had (would the play have come there?).

No mark goes where a line would break the script or mean something else: outside a
function, on a ``func`` line, before ``elif``/``else`` or a match pattern (or where a
deleted block sat in front of one), inside a lambda. Those lines say why instead.
"""

from __future__ import annotations

import difflib
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum

from core.twin import gdscript as gd

LINE_MARK_PREFIX = "_np_hit_l"  # starts with the entry marks' prefix: the probe prints both
_HEAD = re.compile(r"^(elif|else)\b")
_STATEMENT = re.compile(
    r"^(if|for|while|match|class|func|static|var|const|return|pass|break|continue|await|"
    r"assert|elif|else|signal|enum|@)\b"
)


class LineUnknown(StrEnum):
    """Why a changed line has no answer."""

    OUTSIDE = "outside"  # not in a function
    FUNC_LINE = "func_line"  # the function's own signature: its entry mark answers
    LAMBDA = "lambda"  # inside a lambda: it runs when the lambda is called
    BRANCH_HEAD = "branch_head"  # elif, else or a match pattern: no line may go before it
    NO_ENTRY = "no_entry"  # its function has no entry mark
    MARK_INVALID = "mark_invalid"  # the file with the line marks does not pass the check


@dataclass(frozen=True)
class LinePlace:
    """Where the mark of one changed line (or one block of deleted lines) goes."""

    function: str | None
    at: int  # the index of the branch file's line the mark goes before
    indent: str
    deleted: bool = False
    why: LineUnknown | None = None


@dataclass(frozen=True)
class MarkedLine:
    """A changed line and the mark put for it; no mark: ``unknown`` (or ``place.why``) says why."""

    path: str
    place: LinePlace
    mark: str | None = None
    unknown: LineUnknown | None = None


@dataclass(frozen=True)
class LineHits:
    path: str
    function: str | None
    runs: int = 0  # replays that went the compared run's way and passed the line
    deleted: bool = False
    unknown: LineUnknown | None = None


def place_lines(old: str, new: str) -> tuple[LinePlace, ...]:
    """One place per changed line of ``new`` and per block of lines only deleted from ``old``.

    Lines are split on ``\\n`` so that ``at`` indexes the branch file as written.
    """
    before = [line.rstrip("\r") for line in old.split("\n")] if old else []
    after = [line.rstrip("\r") for line in new.split("\n")] if new else []
    old_owner, new_owner = gd.owners(before), gd.owners(after)
    old_start, new_start = _starts(before), _starts(after)
    places: list[LinePlace] = []
    matcher = difflib.SequenceMatcher(a=before, b=after, autojunk=False)
    for tag, a0, a1, b0, b1 in matcher.get_opcodes():
        if tag == "equal":
            continue
        came = [i for i in range(b0, b1) if gd.counts(after[i])]
        for i in came:
            at = new_start[i]
            name, in_lambda = new_owner[i]
            why = _why(after[at], name, in_lambda)
            places.append(LinePlace(name, at, _indent(after[at]), False, why))
        gone = [i for i in range(a0, a1) if gd.counts(before[i])]
        if gone and not came:
            places.append(
                _deleted(before, after, gone[0], b1, old_owner, new_owner, old_start, new_start)
            )
    return tuple(places)


def line_hits(
    lines: Sequence[MarkedLine], usable: Mapping[str, frozenset[str]]
) -> tuple[LineHits, ...]:
    """How many of the ``usable`` replays (run -> marks set) passed each changed line."""
    out = []
    for line in lines:
        place = line.place
        if line.mark is None:
            why = line.unknown or place.why or LineUnknown.NO_ENTRY
            out.append(LineHits(line.path, place.function, 0, place.deleted, why))
            continue
        runs = sum(1 for hit in usable.values() if line.mark in hit)
        out.append(LineHits(line.path, place.function, runs, place.deleted))
    return tuple(out)


def insert_line_marks(text: str, marks: Mapping[int, tuple[str, str]]) -> str:
    """``text`` with ``Engine.set_meta(&"<mark>", true)`` before each line index in ``marks``.

    ``marks`` maps a line's index (``text`` split on ``\\n``) to (indent, mark).
    """
    lines = text.split("\n")
    for at in sorted(marks, reverse=True):
        indent, mark = marks[at]
        lines.insert(at, f'{indent}Engine.set_meta(&"{mark}", true)')
    return "\n".join(lines)


def _deleted(
    before: Sequence[str],
    after: Sequence[str],
    head: int,
    at: int,
    old_owner: Sequence[tuple[str | None, bool]],
    new_owner: Sequence[tuple[str | None, bool]],
    old_start: Sequence[int],
    new_start: Sequence[int],
) -> LinePlace:
    name, in_lambda = old_owner[head]
    indent = _indent(before[old_start[head]])
    following = next((i for i in range(at, len(after)) if gd.counts(after[i])), None)
    if following is not None and new_start[following] != following:
        # Deleted from inside a statement: the statement's start answers.
        at = new_start[following]
        indent = _indent(after[at])
    previous = next((i for i in range(at - 1, -1, -1) if gd.counts(after[i])), None)
    why = _why(before[old_start[head]], name, in_lambda)
    if why is None and (previous is None or new_owner[previous][0] != name):
        why = LineUnknown.OUTSIDE
    if (
        why is None
        and following is not None
        and following == at
        and gd.width(after[following]) == gd.width(indent)
        and _branch_head(after[following])
    ):
        why = LineUnknown.BRANCH_HEAD
    return LinePlace(name, at, indent, True, why)


def _why(line: str, name: str | None, in_lambda: bool) -> LineUnknown | None:
    if name is None:
        return LineUnknown.OUTSIDE
    if gd.FUNC.match(line):
        return LineUnknown.FUNC_LINE
    if in_lambda:
        return LineUnknown.LAMBDA
    if _branch_head(line):
        return LineUnknown.BRANCH_HEAD
    return None


def _branch_head(line: str) -> bool:
    code = gd.code(line).strip()
    if _HEAD.match(code):
        return True
    # A match pattern: a line ending in ":" that is no statement (``var x:`` binds a pattern).
    return code.endswith(":") and (not _STATEMENT.match(code) or code.startswith("var "))


def _indent(line: str) -> str:
    return line[: len(line) - len(line.lstrip(" \t"))]


def _starts(lines: Sequence[str]) -> list[int]:
    """For each line, the line its statement starts on (open brackets, long strings, ``\\``)."""
    out: list[int] = []
    depth = 0
    long_string = False
    joined = False
    start = 0
    for index, line in enumerate(lines):
        if depth <= 0 and not long_string and not joined:
            start = index
        out.append(start)
        depth, long_string = _scan(line, depth, long_string)
        joined = not long_string and gd.code(line).rstrip().endswith("\\")
    return out


def _scan(line: str, depth: int, long_string: bool) -> tuple[int, bool]:
    """Bracket depth and whether a long string is open after ``line``."""
    i = 0
    quote = ""
    while i < len(line):
        if long_string:
            if line.startswith('"""', i):
                long_string = False
                i += 3
            else:
                i += 1
            continue
        c = line[i]
        if quote:
            if c == "\\":
                i += 2
                continue
            if c == quote:
                quote = ""
        elif line.startswith('"""', i):
            long_string = True
            i += 3
            continue
        elif c in "\"'":
            quote = c
        elif c == "#":
            break
        elif c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
        i += 1
    return depth, long_string
