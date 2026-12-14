"""SweepPort on Godot (ADR-0095): ``godot --path <game> --fixed-fps 60 --script
res://nightplay/sweep/np_sweep.gd -- --np-sweep-list=<file> --np-sweep-frames=<n>``.

The frames are fixed (``--fixed-fps``), so what a scene shows after its frames does not
hang on how fast the machine is. Without drawing it runs ``--headless``; drawn, on a hidden
desktop when one is given (ADR-0087), with no vsync to wait for. A Godot that has begun no
new scene for ``scene_limit_s`` is stopped: that scene counts as one that hung.
"""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import BinaryIO, Protocol

from adapters.device_godot.launcher import godot_environment
from core.observe.sweep import BEGIN, SweepPart
from core.ports import ClockPort, RunEnvironmentError

SCRIPT = "res://nightplay/sweep/np_sweep.gd"
FOLDER = "nightplay/sweep"  # inside nightplay/: the only folder NightPlay may add to a game (G4)
POLL_S = 0.5


class _Process(Protocol):
    pid: int

    def wait(self, timeout: float | None = None) -> int: ...

    def kill(self) -> None: ...


class GodotSweep:
    def __init__(self, executable: Path, environ: Mapping[str, str], clock: ClockPort, *,
                 render: bool = False, desktop: str = "",
                 scene_limit_s: float = 60.0) -> None:  # fmt: skip
        self._executable = executable
        self._environ = environ
        self._clock = clock
        self._render = render
        self._desktop = desktop
        self._scene_limit_s = scene_limit_s

    def command(self, game_dir: Path, scenes_file: Path, frames: int) -> list[str]:
        command = [str(self._executable), "--path", str(game_dir), "--fixed-fps", "60"]
        command += ["--disable-vsync"] if self._render else ["--headless"]
        command += ["--script", SCRIPT, "--"]
        return [*command, f"--np-sweep-list={scenes_file}", f"--np-sweep-frames={frames}"]

    def run(self, game_dir: Path, scenes: Sequence[str], log: Path, *, frames: int) -> SweepPart:
        log.parent.mkdir(parents=True, exist_ok=True)
        listed = log.with_suffix(".scenes")
        listed.write_text("\n".join(scenes) + "\n", encoding="utf-8", newline="\n")
        env = godot_environment(log.with_suffix(".appdata"), self._environ)
        command = self.command(game_dir, listed, frames)
        with log.open("wb") as out:
            try:
                process = self._start(command, env, out)
            except OSError as error:
                raise RunEnvironmentError(f"cannot start Godot for the sweep: {error}") from error
            code = self._wait(process, log)
        return SweepPart(log.read_text(encoding="utf-8", errors="replace"), code)

    def _start(self, command: list[str], env: dict[str, str], out: BinaryIO) -> _Process:
        if self._render and self._desktop:
            from adapters.host_system.desktop import start_on_desktop

            return start_on_desktop(command, desktop=self._desktop, env=env,
                                    stdout=out, stderr=out)  # fmt: skip
        return subprocess.Popen(command, stdout=out, stderr=subprocess.STDOUT,
                                stdin=subprocess.DEVNULL, env=env)  # fmt: skip

    def _wait(self, process: _Process, log: Path) -> int | None:
        """Its exit code, or None when it began no new scene for ``scene_limit_s``."""
        begun, since = -1, self._clock.monotonic()
        while True:
            try:
                return process.wait(timeout=POLL_S)
            except subprocess.TimeoutExpired:
                pass
            count = log.read_text(encoding="utf-8", errors="replace").count(BEGIN)
            if count != begun:
                begun, since = count, self._clock.monotonic()
            elif self._clock.monotonic() - since > self._scene_limit_s:
                _kill(process)
                return None


def _kill(process: _Process) -> None:
    # The console executable on Windows starts the engine as a child process.
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)],
                       capture_output=True, check=False)  # fmt: skip
    process.kill()
    process.wait()
