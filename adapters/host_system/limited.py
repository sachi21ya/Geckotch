"""A command with a time limit, as the test writer runs ``claude -p`` (ADR-0076, ADR-0088).

The command runs in its own process group, its output (both streams) in one file. Past
its limit the whole tree is killed (on Windows with ``taskkill /T``, since ``uv run``
and ``claude`` start children), so nothing it started keeps running.
"""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import sys
import time
from collections.abc import Sequence
from pathlib import Path

from core.ports_loop import Finished, MakeError

_NEW_PROCESS_GROUP = 0x00000200
_NO_WINDOW = 0x08000000
KILL_WAIT_S = 60.0  # how long a killed tree may take to end
NO_GODOT_TESTS = '-m "not godot"'


def run_limited(
    command: Sequence[str],
    *,
    cwd: Path,
    out: Path,
    timeout_s: float,
    stdin: str | None = None,
    drop_env: Sequence[str] = (),
) -> Finished:
    """Run ``command`` to its end, or kill its tree at ``timeout_s``. Raises MakeError.

    ``drop_env``: names taken out of its environment (D's writer: ANTHROPIC_API_KEY, ADR-0142)."""
    out.parent.mkdir(parents=True, exist_ok=True)
    # The caller's virtual environment is not the one of the folder the command runs in.
    gone = {"VIRTUAL_ENV", *drop_env}
    env = {k: v for k, v in os.environ.items() if k not in gone}
    env |= {"PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
    # A plain `uv run pytest` the make agent runs leaves the godot tests out (no window, no
    # lock). NIGHTPLAY_GODOT is not touched: tests that are not godot ones read it too.
    env["PYTEST_ADDOPTS"] = NO_GODOT_TESTS
    env["NIGHTPLAY_NO_GODOT"] = "1"  # not undone by -m godot: the tests' guard (PM 11/28)
    started = time.monotonic()
    with out.open("ab") as sink:
        try:
            process = subprocess.Popen(
                list(command),
                cwd=cwd,
                stdin=subprocess.DEVNULL if stdin is None else subprocess.PIPE,
                stdout=sink,
                stderr=subprocess.STDOUT,
                env=env,
                creationflags=_NEW_PROCESS_GROUP | _NO_WINDOW if os.name == "nt" else 0,
                start_new_session=os.name != "nt",
            )
        except OSError as error:
            raise MakeError(f"{command[0]}: {error}") from error
        data = None if stdin is None else stdin.encode("utf-8")
        try:
            process.communicate(input=data, timeout=timeout_s)
            code: int | None = process.returncode
        except subprocess.TimeoutExpired:
            _kill_tree(process)
            code = None
    return Finished(code, time.monotonic() - started)


def _kill_tree(process: subprocess.Popen[bytes]) -> None:
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/T", "/F", "/PID", str(process.pid)],
            capture_output=True,
            check=False,
            timeout=KILL_WAIT_S,
        )
    else:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
    try:
        process.wait(timeout=KILL_WAIT_S)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=KILL_WAIT_S)
