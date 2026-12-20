"""A Unity test run as the lines D reads (ADR-0161), from Unity's NUnit 3 results file.

``Unity.exe -runTests`` writes every test case with its result and its output (what the test
logged, the ``OBSERVE`` lines of Geckotch's Observe.Value among it). Its exit code is not
read: 2 is a failed test and an inconclusive one alike, and a licence fault has given 0 and
198. Each case gives its OBSERVE lines, then ``PASS <name>`` or ``FAIL <name>: <why>``, in the
file's order, the order the tests ran in: the shape a Godot run prints (core/observe/compare).
"""

from __future__ import annotations

import xml.etree.ElementTree as ElementTree
from dataclasses import dataclass

from core.unity.noise import EDITMODE_LINE, said_destroy_in_edit_mode

OBSERVE = "OBSERVE\t"
PASSED = "Passed"
FAILED = ("Failed", "Inconclusive")  # inconclusive: no answer, not a pass
_BAD_IN_NAME = str.maketrans({":": ";", "\t": " ", "\n": " ", "\r": " "})


class ResultsError(Exception):
    """The results file is not an NUnit 3 test run."""


@dataclass(frozen=True)
class Case:
    name: str  # the test's full name, as one word of a PASS or FAIL line
    passed: bool | None  # None: skipped or ignored, said by no line
    why: str  # a failure's first line
    observed: tuple[str, ...]  # its OBSERVE lines
    # Unity said Object.Destroy may not be called from edit mode in it (ADR-0161 addendum 23)
    editmode: bool = False


def read_results(text: str) -> list[Case]:
    """Every test case of an NUnit 3 results file, in its order. Raises ResultsError."""
    try:
        root = ElementTree.fromstring(text)  # Unity's own file on this PC
    except ElementTree.ParseError as error:
        raise ResultsError(str(error)) from error
    if root.tag != "test-run":
        raise ResultsError(f"<{root.tag}> is not <test-run>")
    cases: list[Case] = []
    for case in root.iter("test-case"):
        result = case.get("result", "")
        passed = True if result == PASSED else False if result in FAILED else None
        why = case.findtext("failure/message") or case.get("label") or result
        output = case.findtext("output") or ""
        observed = tuple(
            line.rstrip("\r") for line in output.splitlines() if line.startswith(OBSERVE)
        )
        name = (case.get("fullname") or case.get("name") or "?").translate(_BAD_IN_NAME)
        first = why.strip().splitlines()[0] if why.strip() else result
        editmode = said_destroy_in_edit_mode(output + "\n" + why)
        cases.append(Case(name, passed, first.translate(_BAD_IN_NAME), observed, editmode))
    return cases


def run_lines(cases: list[Case]) -> list[str]:
    """The cases as a Godot run prints them: each case's values, then its PASS or FAIL."""
    lines: list[str] = []
    for case in cases:
        if case.editmode:  # said before its values: core/unity/noise.py
            lines.append(EDITMODE_LINE + case.name)
        lines.extend(case.observed)
        if case.passed is True:
            lines.append(f"PASS {case.name}")
        elif case.passed is False:
            lines.append(f"FAIL {case.name}: {case.why}")
    return lines


def ending(cases: list[Case]) -> int:
    """How the run ended, from its results: 0 when no test failed, else 1."""
    return 1 if any(case.passed is False for case in cases) else 0


def logged_values(text: str) -> list[str]:
    """The OBSERVE lines of Unity's own log: what a run that wrote no results still showed."""
    return [line.rstrip("\r") for line in text.splitlines() if line.startswith(OBSERVE)]
