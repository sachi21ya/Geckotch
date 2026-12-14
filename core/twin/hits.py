"""Did the play pass through the functions a branch changed? (ADR-0056)

A finding says that two versions behaved differently; nothing says whether the play came
near what the branch changed at all. After the branch's compared runs, NightPlay marks the
entry of every changed function in the branch's checkout with one line that sets an
engine meta (`Engine.set_meta(&"_np_hit_<n>", true)`: the observer never reads the
engine's meta, and a name with "_" in front does not notify anything) and plays the same
plan once more. The probe prints which marks were set before it quits.

A replay only answers for its compared run when it went the same way: its trace is held
against the compared run's with the comparison and the noise mask the verdict uses. A
replay that went another way, or printed nothing, answers nothing.

This module knows no game: it reads the diff for the changed functions, writes the marks
into a script's text, reads what a replay printed, and puts it together. The compared runs
and the base are never touched, so no verdict can move.
"""

from __future__ import annotations

import difflib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum

from core.model import FileChange
from core.twin import gdscript as gd
from core.twin.compare import NoiseMask, compare
from core.twin.defaults import restore
from core.twin.lines import LineHits, MarkedLine, line_hits
from core.twin.trace import Trace

SCRIPT_SUFFIX = ".gd"
MARK_PREFIX = "_np_hit_"
HITS_LINE = "[NightPlay] hits:"  # the probe prints the marks set, space-separated


class Unknown(StrEnum):
    """Why a changed function has no answer."""

    LAMBDA = "lambda"  # only lines inside a lambda changed: its entry runs when it is made
    ONE_LINE = "one_line"  # the body is on the func line: no line to put the mark on
    NO_BODY = "no_body"
    NOT_FOUND = "not_found"  # the branch's file has no such function
    SOURCE_INVALID = "source_invalid"  # the branch's own file does not pass the check
    MARK_INVALID = "mark_invalid"  # the file with the marks does not pass the check


@dataclass(frozen=True)
class ChangedFunction:
    path: str  # the file in the repository
    name: str
    in_lambda: bool = False  # every changed line of it is inside a lambda


@dataclass(frozen=True)
class ChangedFunctions:
    functions: tuple[ChangedFunction, ...] = ()
    outside: int = 0  # changed lines of scripts that are in no function
    other_files: int = 0  # changed files that are not scripts


@dataclass(frozen=True)
class Marked:
    text: str
    marks: Mapping[str, str] = field(default_factory=dict)  # function name -> mark
    unknown: Mapping[str, Unknown] = field(default_factory=dict)  # function name -> why


@dataclass(frozen=True)
class FunctionHits:
    path: str
    name: str
    runs: int = 0  # replays that went the compared run's way and passed its entry
    unknown: Unknown | None = None


@dataclass(frozen=True)
class ReplayReach:
    planned: int  # replays started
    same: int  # went the compared run's way and printed what they passed
    differed: int  # went another way
    lost: int  # printed nothing (the game ended by itself, or failed)
    functions: tuple[FunctionHits, ...] = ()
    outside: int = 0
    other_files: int = 0
    lines: tuple[LineHits, ...] = ()  # ADR-0057

    @property
    def passed(self) -> int:
        return sum(1 for function in self.functions if function.runs > 0)

    @property
    def lines_passed(self) -> int:
        return sum(1 for line in self.lines if line.runs > 0)


def changed_functions(changes: Sequence[FileChange]) -> ChangedFunctions:
    """The functions the changed lines of the branch's scripts are in."""
    lambda_only: dict[tuple[str, str], bool] = {}
    outside = 0
    other = 0
    for change in changes:
        if not change.path.endswith(SCRIPT_SUFFIX) or change.binary:
            other += 1
            continue
        old = (change.old or "").splitlines()
        new = (change.new or "").splitlines()
        old_owner = gd.owners(old)
        new_owner = gd.owners(new)
        matcher = difflib.SequenceMatcher(a=old, b=new, autojunk=False)
        for tag, a0, a1, b0, b1 in matcher.get_opcodes():
            if tag == "equal":
                continue
            gone = [old_owner[i] for i in range(a0, a1) if gd.counts(old[i])]
            came = [new_owner[i] for i in range(b0, b1) if gd.counts(new[i])]
            # A line written over is one changed line, not two.
            outside += max(
                sum(1 for name, _ in gone if name is None),
                sum(1 for name, _ in came if name is None),
            )
            for name, in_lambda in (*gone, *came):
                if name is not None:
                    key = (change.path, name)
                    lambda_only[key] = lambda_only.get(key, True) and in_lambda
    functions = tuple(
        ChangedFunction(path, name, in_lambda) for (path, name), in_lambda in lambda_only.items()
    )
    return ChangedFunctions(functions, outside, other)


def insert_marks(text: str, names: Mapping[str, str]) -> Marked:
    """``text`` with ``Engine.set_meta(&"<mark>", true)`` first in each named function.

    ``names`` maps a function's name to its mark. Every function of that name in the file
    (an inner class may have one too) gets the mark.
    """
    lines = text.split("\n")
    inserts: list[tuple[int, str]] = []
    marks: dict[str, str] = {}
    unknown: dict[str, Unknown] = {}
    for index, line in enumerate(lines):
        found = gd.FUNC.match(line)
        if found is None or found[2] not in names:
            continue
        name = found[2]
        end = _signature_end(lines, index)
        if end is None:
            unknown.setdefault(name, Unknown.NO_BODY)
            continue
        if _after_colon(lines[end]):
            unknown.setdefault(name, Unknown.ONE_LINE)
            continue
        body = next((i for i in range(end + 1, len(lines)) if gd.counts(lines[i])), None)
        if body is None or gd.width(lines[body]) <= gd.width(line):
            unknown.setdefault(name, Unknown.NO_BODY)
            continue
        indent = lines[body][: len(lines[body]) - len(lines[body].lstrip(" \t"))]
        inserts.append((end + 1, f'{indent}Engine.set_meta(&"{names[name]}", true)'))
        marks[name] = names[name]
    for at, mark in sorted(inserts, reverse=True):
        lines.insert(at, mark)
    for name in names:
        if name not in marks and name not in unknown:
            unknown[name] = Unknown.NOT_FOUND
    # A function marked once is marked, even if another of its name could not be.
    unknown = {name: why for name, why in unknown.items() if name not in marks}
    return Marked("\n".join(lines), marks, unknown)


def parse_hits(stdout: str) -> frozenset[str] | None:
    """The marks a run set, from the line the probe prints; None when it printed none."""
    found: frozenset[str] | None = None
    for line in stdout.splitlines():
        if line.startswith(HITS_LINE):
            found = frozenset(line[len(HITS_LINE) :].split())
    return found


def same_way(compared: Trace, replay: Trace, mask: NoiseMask, run: str) -> bool:
    """Whether the replay went where the compared run went, as the verdict compares runs."""
    ours, theirs = restore(compared, replay)
    if not isinstance(ours, Trace) or not isinstance(theirs, Trace):
        return False
    return not mask.apply(run, compare(ours, theirs)).keys


def replay_reach(
    changed: ChangedFunctions,
    marks: Mapping[ChangedFunction, str],
    unknown: Mapping[ChangedFunction, Unknown],
    replays: Mapping[str, frozenset[str] | None],
    ways: Mapping[str, bool],
    lines: Sequence[MarkedLine] = (),
) -> ReplayReach:
    """How many replays that went their compared run's way passed each changed function.

    ``replays``: run -> the marks it set (None: it printed nothing); ``ways``: run -> whether
    it went the compared run's way. ``lines``: the changed lines and their marks (ADR-0057).
    """
    lost = sum(1 for hit in replays.values() if hit is None)
    usable = {run: hit for run, hit in replays.items() if hit is not None and ways.get(run, False)}
    differed = len(replays) - lost - len(usable)
    functions = []
    for function in changed.functions:
        why = Unknown.LAMBDA if function.in_lambda else unknown.get(function)
        mark = marks.get(function)
        if why is not None or mark is None:
            why = why or Unknown.NOT_FOUND
            functions.append(FunctionHits(function.path, function.name, 0, why))
            continue
        runs = sum(1 for hit in usable.values() if mark in hit)
        functions.append(FunctionHits(function.path, function.name, runs))
    return ReplayReach(
        len(replays),
        len(usable),
        differed,
        lost,
        tuple(functions),
        changed.outside,
        changed.other_files,
        line_hits(lines, usable),
    )


def _signature_end(lines: Sequence[str], start: int) -> int | None:
    """The line the function's signature ends on (its ``:``), brackets closed."""
    depth = 0
    for i in range(start, len(lines)):
        code = gd.code(lines[i])
        depth += sum(code.count(c) for c in "([{") - sum(code.count(c) for c in ")]}")
        if depth <= 0 and ":" in code:
            return i
    return None


def _after_colon(line: str) -> bool:
    """Whether code follows the signature's last ``:`` (a one-line function)."""
    return not gd.code(line).rstrip().endswith(":")
