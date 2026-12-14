"""The scene sweep (PM 11/27, ADR-0095): every scene of the game opened on its own.

np_sweep.gd opens the scenes one by one, runs each some frames, and prints its tree
(np_observe.gd) and the errors it printed between ``NP_SWEEP_BEGIN`` and ``NP_SWEEP_END``.
A scene that ends the game (a crash, a quit, a time limit) leaves a begin with no end; the
scenes after it are run in a new Godot (``remaining_after``). ``run_text`` puts the parts of
one sweep together as one observe run, so the base's three and the head's two are judged
as any observe run (core/observe/compare.py), each scene's tree, errors, crash and opening
on its own (``group``). An error is kept as its kind, its text without numbers, and only a
kind the base did not show is a finding (``new_errors_only``).
"""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace

from core.observe.compare import OBSERVE, SWEEP, ObservedVerdict

BEGIN = "NP_SWEEP_BEGIN\t"  # <scene>
END = "NP_SWEEP_END\t"  # <scene>
ERROR = "NP_SWEEP_ERROR\t"  # <scene> <text>
OPEN_FAILED = "NP_SWEEP_OPEN_FAILED\t"  # <scene> <why>
LEFT_OUT = ("addons", "nightplay")  # NightPlay's and other add-ons' own scenes
_NUMBER = re.compile(r"0x[0-9a-fA-F]+|\d+")
_SPACE = re.compile(r"\s+")


@dataclass(frozen=True)
class SweepPart:
    """What one Godot printed, and how it ended (None: stopped at the time limit)."""

    text: str
    exit_code: int | None


def sweep_key(scene: str, what: str) -> str:
    return f"{SWEEP}{scene}|{what}"


def scenes_of(files: Iterable[str]) -> list[str]:
    """The scenes to open: the game's .tscn files (paths from its folder, with ``/``), not
    in an add-on's folder, NightPlay's, or a hidden one (``.godot`` among them)."""
    return _game_files(files, ".tscn")


def scripts_of(files: Iterable[str]) -> list[str]:
    """The scripts to make a node of (a game that builds its scenes in code), chosen as
    the scenes are; np_sweep.gd makes one only of a script that is a node and needs no
    argument, and says why not for the others."""
    return _game_files(files, ".gd")


def _game_files(files: Iterable[str], suffix: str) -> list[str]:
    found = []
    for name in files:
        parts = name.split("/")
        if not name.endswith(suffix) or parts[0] in LEFT_OUT:
            continue
        if any(part.startswith(".") for part in parts[:-1]):
            continue
        found.append(f"res://{name}")
    return sorted(found)


def error_kind(text: str) -> str:
    """An error as its kind: numbers and addresses are not part of it."""
    return _SPACE.sub(" ", _NUMBER.sub("#", text)).strip()


def remaining_after(text: str, scenes: Sequence[str]) -> list[str]:
    """The scenes still to open after a Godot that printed ``text`` ended; none when it
    began none (it did not start: starting it again would do the same)."""
    last = None
    for line in text.splitlines():
        for mark in (BEGIN, OPEN_FAILED):
            if line.startswith(mark):
                last = line[len(mark) :].split("\t", 1)[0].rstrip("\r")
    if last is None or last not in scenes:
        return []
    return list(scenes[scenes.index(last) + 1 :])


def run_text(parts: Sequence[SweepPart], scenes: Sequence[str]) -> str:
    """One sweep as one observe run: the trees as printed, then for every scene reached
    whether it opened, the kinds of its errors, and how it ended the game if it did."""
    out: list[str] = []
    errors: dict[str, set[str]] = {}
    opened: dict[str, bool] = {}
    why: dict[str, str] = {}
    crashed: dict[str, str] = {}
    for part in parts:
        current, ended = "", True
        for line in part.text.splitlines():
            line = line.rstrip("\r")
            if line.startswith(OBSERVE):
                out.append(line)
            elif line.startswith(BEGIN):
                current, ended = line[len(BEGIN) :], False
                opened.setdefault(current, True)
                errors.setdefault(current, set())
            elif line.startswith(END):
                ended = True
            elif line.startswith(OPEN_FAILED):
                scene, _, reason = line[len(OPEN_FAILED) :].partition("\t")
                opened[scene] = False
                why[scene] = reason
                errors.setdefault(scene, set())
            elif line.startswith(ERROR):
                scene, _, error = line[len(ERROR) :].partition("\t")
                errors.setdefault(scene, set()).add(error_kind(error))
        if current and not ended:
            code = part.exit_code
            crashed[current] = "timeout" if code is None else f"exit {code}"
    for scene in scenes:
        if scene not in errors:
            continue
        out.append(f"{OBSERVE}{sweep_key(scene, 'opened')}\t{json.dumps(opened[scene])}")
        if scene in why:
            out.append(f"{OBSERVE}{sweep_key(scene, 'why')}\t{json.dumps(why[scene])}")
        out.append(f"{OBSERVE}{sweep_key(scene, 'errors')}\t{json.dumps(sorted(errors[scene]))}")
        out.append(f"{OBSERVE}{sweep_key(scene, 'crashed')}\t"
                   f"{json.dumps(crashed.get(scene, False))}")  # fmt: skip
    return "\n".join(out) + "\n"


@dataclass(frozen=True)
class Tally:
    not_opened: int  # scenes and scripts not opened or made
    crashed: int  # those that ended the game
    why: dict[str, int]  # why they were not opened or made -> how many


def tally(values: Mapping[str, str]) -> Tally:
    """How many scenes and scripts were not opened, why, and how many ended the game."""
    not_opened = sum(1 for k, v in values.items() if k.endswith("|opened") and v == "false")
    crashes = sum(1 for k, v in values.items() if k.endswith("|crashed") and v != "false")
    reasons = Counter(json.loads(v) for k, v in values.items() if k.endswith("|why"))
    return Tally(not_opened, crashes, dict(sorted(reasons.items())))


def new_errors_only(verdict: ObservedVerdict) -> ObservedVerdict:
    """A scene's errors differ only when the head shows a kind the base did not: an error
    gone is the change working, not a finding."""
    kept = tuple(d for d in verdict.differences if not _errors_gone(d.key, d.base, d.branch))
    return replace(verdict, differences=kept)


def _errors_gone(key: str, base: str, branch: str | None) -> bool:
    if not key.startswith(SWEEP) or not key.endswith("|errors") or branch is None:
        return False
    return not set(json.loads(branch)) - set(json.loads(base))
