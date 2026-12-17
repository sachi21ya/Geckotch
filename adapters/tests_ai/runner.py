"""AiTestsPort on Godot: ``godot --headless --path <game> --script res://nightplay/ai_tests/run.gd``.

The run is the one the test writer was told to make (ADR-0059): one PASS or FAIL line per
test, OBSERVE lines from np_observe.gd, done in 5 minutes. The output and a last line
``NP_EXIT <code>`` go to one log file, the shape ``nightplay observe-judge`` reads.
user:// goes to a folder beside the log, so a test cannot touch the player's files.
"""

from __future__ import annotations

import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path

from adapters.device_godot.launcher import godot_environment
from adapters.tests_ai.watch import wait_watching
from core.loop.stall import QUIET_S, STALLED
from core.ports import RunEnvironmentError

RUN_SCRIPT = "res://nightplay/ai_tests/run.gd"
TIMED_OUT = 124  # what `timeout` says, and what observe-judge reads as "stopped"


class GodotAiTests:
    """``run_args``: more of Godot's own args, such as the sped-up ones (ADR-0134)."""

    def __init__(
        self, executable: Path, environ: Mapping[str, str], run_args: Sequence[str] = ()
    ) -> None:
        self._executable = executable
        self._environ = environ
        self._run_args = tuple(run_args)

    def run(self, game_dir: Path, log: Path, *, timeout_s: float) -> None:
        log.parent.mkdir(parents=True, exist_ok=True)
        env = godot_environment(log.with_suffix(".appdata"), self._environ)
        command = [str(self._executable), "--headless", *self._run_args, "--path", str(game_dir)]
        command += ["--script", RUN_SCRIPT]
        with log.open("wb") as out:
            try:
                process = subprocess.Popen(
                    command, stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=env
                )
            except OSError as error:
                raise RunEnvironmentError(
                    f"cannot start Godot for the AI tests: {error}"
                ) from error
            waited, stopped = wait_watching(process, log, timeout_s, runner=RUN_SCRIPT)
            code = TIMED_OUT if waited is None else waited
            if stopped:  # the runner stopped at a script error (ADR-0154)
                out.write(f"\n{STALLED} {QUIET_S:g}\n".encode())
        with log.open("a", encoding="utf-8") as out:
            out.write(f"\nNP_EXIT {code}\n")
