"""Differences of a Unity run that say little of the game (ADR-0161 addendum 23).

- Log values: a written test listened to Unity's log (``Application.logMessageReceived``) and
  observed what it heard, its count and lines, under a name with a ``log`` or ``logs`` word
  (``probe.logs.count``, ``probe.logs[0]``, ``debugLogs``). A debug line taken out of the game
  changes them while the game does the same. Both are needed: a name alone may be the game's
  own state (a combat log), and a test that listens may observe other values too.
- Edit mode values: in EditMode, ``Object.Destroy`` does nothing; Unity says it may not be
  called from edit mode. A test in whose run Unity said that ran the game otherwise than the
  game runs: its values may differ because of where the test runs, not of the change.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

from core.observe.compare import OBSERVE

EDITMODE_LINE = "NP_EDITMODE_DESTROY\t"  # a run's line: <test> said it (core/unity/results.py)
_EDITMODE = re.compile(r"may not be called from edit mode", re.IGNORECASE)
_LISTENS = re.compile(r"\blogMessageReceived(?:Threaded)?\b")
_COMMENT = re.compile(r"//[^\n]*|/\*.*?\*/", re.DOTALL)
_PART = re.compile(r"[./\[\]#]")
# a word log or logs: the whole part, after _ or -, or a camel-case word (debugLogs), not the
# end of another word (dialog, catalog, backlog)
_SEPARATED = re.compile(r"[_-]logs?$", re.IGNORECASE)
_CAMEL = re.compile(r"[a-z0-9]Logs?$")

Kind = Literal["logs", "editmode"]


def said_destroy_in_edit_mode(text: str) -> bool:
    """Unity said Object.Destroy (or its kin) may not be called from edit mode."""
    return _EDITMODE.search(text) is not None


def listens_to_logs(sources: Iterable[str]) -> bool:
    """A test (C# text, its comments left out) listens to Unity's log."""
    return any(_LISTENS.search(_COMMENT.sub("", text)) for text in sources)


def is_log_value(key: str) -> bool:
    """A part of the key is the word log or logs."""
    return any(_log_word(part) for part in _PART.split(key) if part)


def _log_word(part: str) -> bool:
    if part.lower() in ("log", "logs"):
        return True
    if _SEPARATED.search(part):
        return True
    return _CAMEL.search(part) is not None


def edit_mode_tests(text: str) -> set[str]:
    """The tests a run's lines say Unity said it of."""
    return {line[len(EDITMODE_LINE):].strip() for line in text.splitlines()
            if line.startswith(EDITMODE_LINE)}  # fmt: skip


def keys_of(text: str, tests: set[str]) -> set[str]:
    """The values ``tests`` observed in a run: a test's values come before its PASS or FAIL."""
    keys: set[str] = set()
    pending: list[str] = []
    for line in text.splitlines():
        line = line.rstrip("\r")
        if line.startswith(OBSERVE):
            parts = line.split("\t", 2)
            if len(parts) == 3:
                pending.append(parts[1])
        elif line.startswith(("PASS ", "FAIL ")):
            name = (
                line[5:].split(":", 1)[0].strip() if line.startswith("FAIL ") else line[5:].strip()
            )
            if name in tests:
                keys.update(pending)
            pending = []
    return keys


@dataclass(frozen=True)
class Noise:
    """What to set apart in one D: whether a test listens to logs, and the edit mode tests and
    their values in any run before or after."""

    logs: bool = False
    editmode_tests: frozenset[str] = frozenset()
    editmode_keys: frozenset[str] = frozenset()

    def kind(self, key: str) -> Kind | None:
        if key in self.editmode_keys:
            return "editmode"
        if self.logs and is_log_value(key):
            return "logs"
        return None


def noise_of(sources: Iterable[str], runs: Iterable[str]) -> Noise:
    """``sources``: the written tests' C#; ``runs``: every run's lines."""
    texts = list(runs)
    tests = set().union(*(edit_mode_tests(text) for text in texts)) if texts else set()
    keys = set().union(*(keys_of(text, tests) for text in texts)) if tests else set()
    return Noise(listens_to_logs(sources), frozenset(tests), frozenset(keys))
