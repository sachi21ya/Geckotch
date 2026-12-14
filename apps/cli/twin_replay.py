"""Replay a branch's play with a mark in each changed function and line (ADR-0056, 0057).

After the branch's compared runs, the changed functions of its checkout get one line each
(core/twin/hits.py) and the play is run once more, checkpoints included, the game's tests
not. Each replay is held against the compared run of the same number; only replays that
went the same way answer. The files are put back afterwards, whatever happened.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path

from adapters.device_godot.check_script import script_parses
from apps.cli.godot_project import GodotProject
from apps.cli.twin_steps import EXPLORE, SCENARIO, Pass, PassContext, observe
from core.model import FileChange
from core.twin import NoiseMask, ReplayReach, Trace, changed_functions
from core.twin.hits import (
    MARK_PREFIX,
    SCRIPT_SUFFIX,
    ChangedFunction,
    Unknown,
    insert_marks,
    replay_reach,
    same_way,
)
from core.twin.lines import (
    LINE_MARK_PREFIX,
    LineUnknown,
    MarkedLine,
    insert_line_marks,
    place_lines,
)

# (the project folder, the script's res:// path) -> whether it parses
Checker = Callable[[Path, str], bool]


def replay_hits(
    context: PassContext,
    project: GodotProject,
    workspace: Path,
    files: Sequence[FileChange] | None,
    compared: Pass,
    mask: NoiseMask,
    checker: Checker | None = None,
) -> ReplayReach | None:
    """Which changed functions a replay of the branch's play passed; None if not asked."""
    if files is None:
        return None
    runs = {
        run: unit
        for run, unit in compared.units.items()
        if run.startswith((EXPLORE, SCENARIO)) and isinstance(unit, Trace)
    }
    if not runs:
        return None
    changed = changed_functions(files)
    check = checker or (lambda game, res: script_parses(project.executable, game, res))
    done = Marking()
    try:
        mark_changes(changed.functions, files, project.game, workspace, check, done)
        if not done.marks:
            return replay_reach(changed, done.marks, done.unknown, {}, {}, done.lines)
        again = observe(
            replace(context, tests=None, only=None, checkpoints=True), project, workspace
        )
    finally:
        for file, data in done.originals.items():
            file.write_bytes(data)
    ways = {
        run: isinstance(unit, Trace) and same_way(runs[run], unit, mask, run)
        for run, unit in again.units.items()
        if run in runs
    }
    replays = {run: again.hits.get(run) for run in runs}
    return replay_reach(changed, done.marks, done.unknown, replays, ways, done.lines)


@dataclass
class Marking:
    """What went into the branch's checkout: entry marks (ADR-0056) and line marks (ADR-0057)."""

    marks: dict[ChangedFunction, str] = field(default_factory=dict)
    unknown: dict[ChangedFunction, Unknown] = field(default_factory=dict)
    lines: list[MarkedLine] = field(default_factory=list)
    originals: dict[Path, bytes] = field(default_factory=dict)


def mark_changes(
    functions: Sequence[ChangedFunction],
    files: Sequence[FileChange],
    game: Path,
    workspace: Path,
    check: Checker,
    done: Marking,
) -> None:
    """Put the marks into the checkout; ``done`` holds the originals even if this fails."""
    by_file: dict[str, list[ChangedFunction]] = {}
    for function in functions:
        if not function.in_lambda:
            by_file.setdefault(function.path, []).append(function)
    scripts = [c for c in files if c.path.endswith(SCRIPT_SUFFIX) and not c.binary]
    numbers = _Numbers()
    for change in scripts:
        _mark_file(change, by_file.get(change.path, []), game, workspace, check, done, numbers)


@dataclass
class _Numbers:
    entry: int = 0
    line: int = 0


def _mark_file(
    change: FileChange,
    wanted: Sequence[ChangedFunction],
    game: Path,
    workspace: Path,
    check: Checker,
    done: Marking,
    numbers: _Numbers,
) -> None:
    file = workspace / change.path
    res = _res(file, game)
    data = file.read_bytes() if res is not None else None
    text = data.decode("utf-8", errors="replace") if data is not None else change.new or ""
    places = place_lines(change.old or "", text)

    def lines_unknown(why: LineUnknown) -> None:
        done.lines.extend(MarkedLine(change.path, p, None, p.why or why) for p in places)

    if not wanted:
        lines_unknown(LineUnknown.NO_ENTRY)
        return
    if res is None or data is None:
        done.unknown.update(dict.fromkeys(wanted, Unknown.NOT_FOUND))
        lines_unknown(LineUnknown.NO_ENTRY)
        return
    if not check(game, res):
        done.unknown.update(dict.fromkeys(wanted, Unknown.SOURCE_INVALID))
        lines_unknown(LineUnknown.NO_ENTRY)
        return
    names: dict[str, str] = {}
    for function in wanted:
        names[function.name] = f"{MARK_PREFIX}{numbers.entry}"
        numbers.entry += 1
    entries = insert_marks(text, names)
    if not entries.marks:
        done.unknown.update({f: entries.unknown.get(f.name, Unknown.NOT_FOUND) for f in wanted})
        lines_unknown(LineUnknown.NO_ENTRY)
        return
    at_marks: dict[int, tuple[str, str]] = {}
    line_marks: list[str | None] = []
    for place in places:
        if place.why is not None or place.function not in entries.marks:
            line_marks.append(None)
            continue
        if place.at not in at_marks:
            at_marks[place.at] = (place.indent, f"{LINE_MARK_PREFIX}{numbers.line}")
            numbers.line += 1
        line_marks.append(at_marks[place.at][1])
    done.originals[file] = data
    lines_invalid = False
    if at_marks:
        file.write_bytes(
            insert_marks(insert_line_marks(text, at_marks), names).text.encode("utf-8")
        )
        lines_invalid = not check(game, res)
    if not at_marks or lines_invalid:
        # Entry marks alone, as ADR-0056 has them.
        file.write_bytes(entries.text.encode("utf-8"))
        if not check(game, res):
            file.write_bytes(data)
            done.unknown.update(dict.fromkeys(wanted, Unknown.MARK_INVALID))
            lines_unknown(LineUnknown.MARK_INVALID)
            return
    for function in wanted:
        if function.name in entries.marks:
            done.marks[function] = entries.marks[function.name]
        else:
            done.unknown[function] = entries.unknown.get(function.name, Unknown.NOT_FOUND)
    for place, mark in zip(places, line_marks, strict=True):
        if mark is not None and not lines_invalid:
            done.lines.append(MarkedLine(change.path, place, mark))
            continue
        why = LineUnknown.MARK_INVALID if mark is not None else place.why or LineUnknown.NO_ENTRY
        done.lines.append(MarkedLine(change.path, place, None, why))


def _res(file: Path, game: Path) -> str | None:
    if not file.is_file():
        return None
    try:
        return "res://" + file.resolve().relative_to(game.resolve()).as_posix()
    except ValueError:
        return None
