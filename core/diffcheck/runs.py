"""What D's report says beside the judgement (ADR-0142).

- Tests defined against tests reported: run.gd calls every ``test_`` function of the
  ``test_*.gd`` files beside it and prints one PASS or FAIL line each. A run that printed fewer
  names than there are functions lost tests without a word, as fsg did when it quit as it
  started.
- SCRIPT ERRORs the after version alone showed: a test may PASS while the game's script fails
  under it, and the judge does not see that. An error is Godot's
  ``SCRIPT ERROR:`` line with the ``at:`` line under it; numbers (lines, ids) are not part of
  what is compared, so an error that moved down the file is the same error.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from core.observe.compare import ObservedRun
from core.observe.sweep import error_kind

TEST_FILE = re.compile(r"test_[^/\\]*\.gd")
TEST_FUNC = re.compile(r"^func\s+(test_\w*)\s*\(", re.MULTILINE)
# A Unity test (ADR-0161 addendum 1): a method whose attributes, between the code before it and
# its declaration, name NUnit's Test or TestCase or the framework's UnityTest
CS_METHOD = re.compile(r"[;{}]([^;{}]*?)\b(?:IEnumerator|void|Task)\s+(\w+)\s*\(")
CS_TEST_ATTRIBUTE = re.compile(r"\[[^\]]*\b(?:Test|TestCase|UnityTest)\b[^\]]*\]")
CS_COMMENT = re.compile(r"//[^\n]*|/\*.*?\*/", re.DOTALL)
SCRIPT_ERROR = "SCRIPT ERROR:"
AT = "at:"


@dataclass(frozen=True)
class ShortRun:
    run: str  # before-1, after-2, ...
    defined: int
    reported: int


@dataclass(frozen=True)
class NewError:
    text: str  # as the first after-run printed it
    runs: int  # how many after-runs printed it


def defined_tests(files: Mapping[str, str]) -> tuple[str, ...]:
    """``file:function`` of every test function at the top of a ``test_*.gd`` (name -> text)."""
    return tuple(
        f"{name}:{match.group(1)}"
        for name in sorted(files)
        if TEST_FILE.fullmatch(name)
        for match in TEST_FUNC.finditer(files[name])
    )


def defined_cs_tests(files: Mapping[str, str]) -> tuple[str, ...]:
    """``file:method`` of every [Test] or [UnityTest] method of the ``*.cs`` files (name ->
    text); a [TestCase] method once, however many cases it has."""
    return tuple(
        f"{name}:{method}"
        for name in sorted(files)
        if name.endswith(".cs")
        for method in dict.fromkeys(
            m.group(2)
            for m in CS_METHOD.finditer(CS_COMMENT.sub("", files[name]))
            if CS_TEST_ATTRIBUTE.search(m.group(1))
        )
    )


def short_runs(defined: int, runs: Sequence[tuple[str, ObservedRun]]) -> list[ShortRun]:
    """The runs that reported fewer tests than ``defined`` (a stopped run reports none)."""
    return [
        ShortRun(name, defined, len(run.tests)) for name, run in runs if len(run.tests) < defined
    ]


def script_errors(text: str) -> list[str]:
    """Each SCRIPT ERROR of one run's output, with where it was when Godot said so."""
    lines = [line.strip() for line in text.splitlines()]
    found = []
    for index, line in enumerate(lines):
        if not line.startswith(SCRIPT_ERROR):
            continue
        after = lines[index + 1] if index + 1 < len(lines) else ""
        found.append(f"{line} {after}" if after.startswith(AT) else line)
    return found


def new_script_errors(before: Sequence[str], after: Sequence[str]) -> list[NewError]:
    """The errors of the after-runs' outputs that no before-run's output showed."""
    seen = {error_kind(error) for text in before for error in script_errors(text)}
    first: dict[str, str] = {}
    counts: dict[str, int] = {}
    for text in after:
        kinds: dict[str, str] = {}
        for error in script_errors(text):
            kinds.setdefault(error_kind(error), error)
        for kind, error in kinds.items():
            if kind in seen:
                continue
            first.setdefault(kind, error)
            counts[kind] = counts.get(kind, 0) + 1
    return [NewError(first[kind], counts[kind]) for kind in first]
