"""D's options and exit codes (apps/cli/diff.py), apart so that the stages and one writer's
D (apps/cli/diff_go.py) can use them without importing the command."""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum
from pathlib import Path

from apps.cli.run import ExitCode
from core.diffcheck.model import Verdict

WRITER_MINUTES = 15.0  # what the request tells the writer, and its time limit (h2-write.py)


class DiffExit(IntEnum):
    """D's own exit codes beside ExitCode's 0-3."""

    UNDECIDED = 4  # the runs cannot say whether anything changed
    NO_TESTS = 5  # the writer wrote no tests (not signed in, an error, or nothing)
    # --stage judge: the gate failed, and the second writer's place is made: write and judge
    # again (diff_stages.WRITE_AGAIN; ADR-0161 addendum 25)
    WRITE_AGAIN = 6


EXITS: dict[Verdict, int] = {"gate_failed": ExitCode.FAILED, "no_tests": DiffExit.NO_TESTS,
                             "undecided": DiffExit.UNDECIDED,
                             "base_did_not_run": DiffExit.UNDECIDED}  # fmt: skip


@dataclass(frozen=True)
class DiffOptions:
    project: Path  # the folder with nightplay/nightplay.yaml
    before: str = "HEAD~1"
    after: str = "HEAD"
    work: Path | None = None
    minutes: float = WRITER_MINUTES
    twice: bool = False  # two writers apart, told when either tells (ADR-0147)
    # a second writer when the gate fails (ADR-0150); None: as the engine says, on for Unity
    # and off for Godot (ADR-0161 addendum 27)
    retry_gate: bool | None = None
    # Unity: a version that does not compile only for code the players never get (Editor
    # folders, test assemblies) compiled without it (ADR-0161 addendum 32)
    drop_editor: bool = True
    # Unity: the Test Framework the Editor ships added to the copies' manifest when the project
    # does not list it (ADR-0161 addendum 33)
    add_test_framework: bool = True
    # one stage alone, in ``place``: prepare, write or judge (ADR-0157); "all": one go
    stage: str = "all"
    place: Path | None = None
