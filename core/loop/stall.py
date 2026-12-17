"""A test run whose runner has stopped for good (ADR-0154).

Godot runs ``--script res://ai_tests/run.gd`` until the script calls ``quit()``. When a SCRIPT
ERROR stops the runner's own function that the engine called (``_initialize``, or one it called
deferred or resumed), that function ends there and its ``quit()`` never comes: Godot then idles
until the run's time limit (360 s in D, 300 s at the gate). Godot 4.7.2 says so in its output: a
SCRIPT ERROR whose backtrace has the one frame, in the runner.

An error in a function the runner called (a test) returns null to the runner, which goes on: its
backtrace has more frames. A parse error of a file the runner loads stops nothing by itself. An
awaited helper of the runner that stops also has one frame, but its awaiter goes on: so a stall is
only told while nothing a test prints (PASS, FAIL, OBSERVE) has come after the error. The adapter
also waits for a quiet time before it stops Godot.
"""

from __future__ import annotations

import re

RUNNER = "res://ai_tests/run.gd"
STALLED = "NP_STALLED"  # the line the adapter writes when it stopped a stalled run
QUIET_S = 30.0  # no new output for this long after a stall before Godot is stopped
SCRIPT_ERROR = "SCRIPT ERROR:"
FRAME = re.compile(r"^\s*\[(\d+)\]\s+\S+\s+\((res://[^:)]+):\d+\)")
LOADING = ("Parse Error:", "Compile Error:")
ALIVE = ("PASS ", "FAIL ", "OBSERVE\t")
OTHER = ("ERROR:", "WARNING:")  # Godot's other messages, with backtraces of their own


def stalled(text: str, runner: str = RUNNER) -> bool:
    """Whether the output shows the runner stopped at an error and printed nothing test-like
    after it."""
    stop = False
    lines = text.splitlines()
    for index, line in enumerate(lines):
        if line.startswith(ALIVE):
            stop = False
        elif line.startswith(SCRIPT_ERROR) and not any(word in line for word in LOADING):
            frames = _frames(lines, index + 1)
            if len(frames) == 1 and frames[0] == runner:
                stop = True
    return stop


def _frames(lines: list[str], start: int) -> list[str]:
    """The files of the backtrace under one SCRIPT ERROR (up to the next SCRIPT ERROR)."""
    found = []
    for line in lines[start:]:
        if line.startswith((SCRIPT_ERROR, *OTHER, *ALIVE)):
            break
        match = FRAME.match(line)
        if match:
            found.append(match.group(2))
    return found
