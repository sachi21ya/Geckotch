"""GameTestsPort on GUT, Godot's unit test addon (ADR-0022).

The game's test suite is run as the game's developers run it
(``godot --headless -s addons/gut/gut_cmdln.gd -gconfig=...``), with three differences:

- the pre-run hook is NightPlay's (godot_addon/twin/gut_hook.gd). It runs the hook the
  game configured first, then starts the observer and marks every test in the trace;
- ``--fixed-fps``: every frame is the same length whatever the machine's load, so that
  two versions of the game run the same frames in the same test;
- every test script runs in a Godot process of its own, a few at a time. What one test
  leaves behind (frame counters, the random generator, a singleton's state) then stays
  inside its script, and two versions of the game start every script from the same state.

``user://`` is pointed at a folder of the process (APPDATA), so a test cannot touch the
player's files and parallel processes cannot touch each other's.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Collection, Mapping
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path, PurePosixPath

from adapters.device_godot.launcher import godot_environment
from adapters.device_godot.twin import GUT_HOOK, TRACE_FILE
from core.model import GameTestsRun
from core.ports import RunEnvironmentError

GUT_CONFIG = ".gutconfig.json"
GUT_SCRIPT = "addons/gut/gut_cmdln.gd"
DEFAULT_PARALLEL = 4  # Godot processes at once
DEFAULT_TIMEOUT_S = 1200.0


def gut_test_files(game_dir: Path, config: Mapping[str, object]) -> list[str]:
    """The test scripts GUT would collect from the config's ``dirs``, as res:// paths."""
    prefix = str(config.get("prefix", "test_"))
    suffix = str(config.get("suffix", ".gd"))
    dirs = config.get("dirs", [])
    out: list[str] = []
    for raw in dirs if isinstance(dirs, list) else []:
        folder = game_dir / str(raw).removeprefix("res://")
        if not folder.is_dir():
            continue
        found = folder.rglob("*") if config.get("include_subdirs") else folder.glob("*")
        for path in sorted(found):
            if path.is_file() and path.name.startswith(prefix) and path.name.endswith(suffix):
                out.append("res://" + path.relative_to(game_dir).as_posix())
    return out


class GutTests:
    def __init__(
        self,
        executable: Path,
        *,
        fixed_fps: int = 60,
        parallel: int = DEFAULT_PARALLEL,
        timeout_s: float = DEFAULT_TIMEOUT_S,
        environ: Mapping[str, str] = os.environ,
    ) -> None:
        self._executable = executable
        self._fixed_fps = fixed_fps
        self._parallel = max(1, parallel)
        self._timeout_s = timeout_s
        self._environ = environ

    def available(self, game_dir: Path) -> bool:
        return (game_dir / GUT_CONFIG).is_file() and (game_dir / GUT_SCRIPT).is_file()

    def run(
        self,
        game_dir: Path,
        out_dir: Path,
        *,
        seed: int,
        scripts: Collection[str] | None = None,
    ) -> GameTestsRun:
        if not self.available(game_dir):
            raise RunEnvironmentError(f"no GUT tests in {game_dir} ({GUT_CONFIG})")
        try:
            config = json.loads((game_dir / GUT_CONFIG).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise RunEnvironmentError(f"cannot read {GUT_CONFIG}: {error}") from error
        if not isinstance(config, dict):
            raise RunEnvironmentError(f"{GUT_CONFIG} is not a mapping")
        files = gut_test_files(game_dir, config)
        if scripts is not None:
            files = [file for file in files if PurePosixPath(file).name in scripts]
        out_dir.mkdir(parents=True, exist_ok=True)

        def one(index: int) -> tuple[Path, str | None]:
            folder = out_dir / f"script{index:03d}"
            return self._run_script(game_dir, folder, config, files[index], seed)

        with ThreadPoolExecutor(max_workers=self._parallel) as pool:
            done = list(pool.map(one, range(len(files))))
        problems = tuple(problem for _, problem in done if problem is not None)
        return GameTestsRun(tuple(trace for trace, _ in done), problems)

    def _run_script(
        self,
        game_dir: Path,
        folder: Path,
        config: Mapping[str, object],
        script: str,
        seed: int,
    ) -> tuple[Path, str | None]:
        folder.mkdir(parents=True, exist_ok=True)
        own = dict(config)
        own.update({"dirs": [], "tests": [script], "should_exit": True})
        own["pre_run_script"] = GUT_HOOK.as_posix()
        config_file = folder / "gutconfig.json"
        config_file.write_text(json.dumps(own), encoding="utf-8")
        trace = folder / TRACE_FILE
        env = godot_environment(folder / "appdata", self._environ)
        env["NIGHTPLAY_TWIN_TRACE"] = trace.as_posix()
        env["NIGHTPLAY_TWIN_PRE_RUN"] = str(config.get("pre_run_script", ""))
        env["NIGHTPLAY_TWIN_SEED"] = str(seed)
        command = [
            str(self._executable),
            "--headless",
            "--fixed-fps",
            str(self._fixed_fps),
            "--path",
            str(game_dir),
            "-s",
            GUT_SCRIPT,
            f"-gconfig={config_file.as_posix()}",
        ]
        with (
            (folder / "gut_stdout.log").open("wb") as out,
            (folder / "gut_stderr.log").open("wb") as err,
        ):
            try:
                process = subprocess.Popen(
                    command, stdout=out, stderr=err, stdin=subprocess.DEVNULL, env=env
                )
            except OSError as error:
                raise RunEnvironmentError(f"cannot start Godot for the tests: {error}") from error
            try:
                process.wait(timeout=self._timeout_s)
            except subprocess.TimeoutExpired:
                kill_tree(process)
                return trace, f"{script}: did not finish in {self._timeout_s:.0f} s"
        return trace, None


def kill_tree(process: subprocess.Popen[bytes]) -> None:
    # The console executable on Windows starts the engine as a child process.
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(process.pid)], capture_output=True, check=False
        )
    process.kill()
    process.wait()
