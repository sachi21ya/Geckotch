"""Which tests are v6's (ADR-0121). ``make-tests`` marks the tests the gate passed: beside the tests
folder (``nightplay/ai_tests-made.json``, never copied with them), a digest of every file in it.
Tests with no mark, or changed since (an agent wrote or edited them), are not v6's: the check
still runs them, after the gate's paths check, and says v6's numbers do not hold for it."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from core.loop.write import outside_paths

MARK_SUFFIX = "-made.json"  # ai_tests -> ai_tests-made.json


def mark_made(tests: Path, *, at: str) -> None:
    said = {"format": "nightplay/made-tests@1", "at": at, "digest": _digest(tests)}
    _mark(tests).write_text(json.dumps(said) + "\n", encoding="utf-8")


def made_by_writer(tests: Path) -> bool:
    try:
        said = json.loads(_mark(tests).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(said, dict) and said.get("digest") == _digest(tests)


def outside_files(tests: Path) -> list[str]:
    """The gate's paths check (apps/cli/write_gate.py): test files naming a path outside the game,
    as ``<file>:<line>``."""
    return [f"{p.name}:{n}" for p in sorted(tests.rglob("*.gd"))
            for n in outside_paths(p.read_text("utf-8", "replace"))]  # fmt: skip


def _mark(tests: Path) -> Path:
    return tests.with_name(tests.name + MARK_SUFFIX)


def _digest(tests: Path) -> str:
    whole = hashlib.sha1()
    for file in sorted(p for p in tests.rglob("*") if p.is_file()):
        whole.update(file.relative_to(tests).as_posix().encode("utf-8") + b"\0")
        whole.update(hashlib.sha1(file.read_bytes()).hexdigest().encode("ascii") + b"\n")
    return whole.hexdigest()
