"""Waiting for a test run's Godot while reading its log (ADR-0154).

A runner script that stopped at a script error never calls ``quit()``, and Godot idles until the
time limit. The log is read as it grows; when it shows such a stop (core/loop/stall.py) and nothing
new has come for ``quiet_s``, Godot is stopped then and not at the limit.
"""

from __future__ import annotations

import codecs
import subprocess
import time
from pathlib import Path

from adapters.tests_gut.runner import kill_tree
from core.loop.stall import QUIET_S, RUNNER, stalled

POLL_S = 1.0


def wait_watching(
    process: subprocess.Popen[bytes],
    log: Path,
    timeout_s: float,
    *,
    runner: str = RUNNER,
    quiet_s: float = QUIET_S,
) -> tuple[int | None, bool]:
    """Godot's exit code, None when it was stopped; and whether it was stopped as stalled."""
    began = time.monotonic()
    deadline = began + timeout_s
    decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
    text, offset, grew = "", 0, began
    while True:
        left = deadline - time.monotonic()
        if left <= 0:
            kill_tree(process)
            return None, False
        try:
            return process.wait(timeout=min(POLL_S, left)), False
        except subprocess.TimeoutExpired:
            pass
        new = _read_from(log, offset)
        now = time.monotonic()
        if new:
            offset += len(new)
            text += decoder.decode(new)
            grew = now
        elif now - grew >= quiet_s and stalled(text, runner):
            kill_tree(process)
            return None, True


def _read_from(log: Path, offset: int) -> bytes:
    try:
        with log.open("rb") as said:
            said.seek(offset)
            return said.read()
    except OSError:
        return b""
