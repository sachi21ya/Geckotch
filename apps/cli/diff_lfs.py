"""Tests that failed because git LFS contents were missing (ADR-0161 addendum 28): a run with a
failed test whose Unity log says it could not load a file that is an LFS pointer in the run's
tree. D then cannot say whether the change changed anything: "undecided" (lfs_missing)."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from apps.cli.observe import read_run
from core.unity.lfs import POINTER, is_pointer, load_failures

UNITY_LOGS = (".unity.log", ".retry.unity.log")  # Unity's own logs beside a run's (unity.py)


def pointer_failures(runs: Sequence[tuple[Path, Sequence[Path]]]) -> list[str]:
    """The files (the project's paths) that runs with a failed test could not load as they
    were LFS pointers; ``runs``: each run's log and the game folders it may have run in."""
    found: dict[str, None] = {}
    for log, games in runs:
        if all(read_run(log).tests.values()):  # no test failed in it
            continue
        said = "\n".join(log.with_suffix(end).read_text("utf-8", "replace")
                         for end in UNITY_LOGS if log.with_suffix(end).is_file())  # fmt: skip
        for path in load_failures(said):
            if any(_pointer(game / path) for game in games):
                found[path] = None
    return list(found)


def _pointer(file: Path) -> bool:
    try:
        with file.open("rb") as read:
            return is_pointer(read.read(len(POINTER) + 3))
    except OSError:
        return False
