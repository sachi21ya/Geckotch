"""Export a release build and prove the addon is not in it (ADR-0014, item 7)."""

from __future__ import annotations

import re
import socket
import subprocess
from dataclasses import dataclass
from pathlib import Path

from adapters.device_godot.launcher import free_port, godot_environment

# What must not be in a release build: any file of the addon, or a setting naming it.
MARKERS: tuple[bytes, ...] = (
    b"addons/nightplay/boot.tscn",
    b"addons/nightplay/boot.gd",
    b"addons/nightplay/probe.gd",
    b"addons/nightplay/rules_api.gd",
    b"addons/nightplay/watchers.gd",
    b"addons/nightplay/checkpoint_file.gd",
    b"addons/nightplay/pointer.gd",
    b"addons/nightplay/sounds.gd",
    b"addons/nightplay/space.gd",
    b"addons/nightplay/loads.gd",
    b"addons/nightplay/expressions.gd",
    b"addons/nightplay/tape.gd",
    b"addons/nightplay/entry.gd",
    b"addons/nightplay/probe_boot.gd",
    b"autoload/NightPlay",
)
_CHUNK = 8 * 1024 * 1024
_ERROR_LINE = re.compile(r"^\s*(?:SCRIPT |USER )?ERROR:")
# Printed by the engine on every normal exit; not caused by the build.
_EXIT_NOISE = re.compile(r"still in use at exit|leaked at exit")


class ExportFailedError(Exception):
    pass


@dataclass(frozen=True)
class ExportCheck:
    build: Path
    files_with_marker: tuple[str, ...]
    startup_errors: tuple[str, ...]
    port_open: bool

    @property
    def ok(self) -> bool:
        return not (self.files_with_marker or self.startup_errors or self.port_open)


def check_export(
    executable: Path,
    game_dir: Path,
    out_dir: Path,
    *,
    preset: str = "Windows",
    export_timeout_s: float = 900.0,
    run_frames: int = 60,
) -> ExportCheck:
    out_dir.mkdir(parents=True, exist_ok=True)
    build = out_dir / "game.exe"
    env = godot_environment(out_dir / "appdata")
    export = subprocess.run(
        [
            str(executable),
            "--headless",
            "--path",
            str(game_dir),
            "--export-release",
            preset,
            str(build),
        ],
        capture_output=True,
        timeout=export_timeout_s,
        check=False,
        env=env,
    )
    (out_dir / "export.log").write_bytes(export.stdout + export.stderr)
    if export.returncode != 0 or not build.is_file():
        raise ExportFailedError(
            f"export failed (exit {export.returncode}); see {out_dir / 'export.log'}"
        )
    marked = tuple(
        path.name
        for path in sorted(out_dir.iterdir())
        if path.is_file() and _contains(path, MARKERS)
    )
    port = free_port()
    run = subprocess.run(
        [str(build), "--headless", "--quit-after", str(run_frames), "--", f"--np-port={port}"],
        capture_output=True,
        timeout=120,
        check=False,
        env=env,
    )
    output = (run.stdout + run.stderr).decode("utf-8", errors="replace")
    (out_dir / "run.log").write_text(output, encoding="utf-8")
    errors = tuple(
        line.strip()
        for line in output.splitlines()
        if _ERROR_LINE.match(line) and not _EXIT_NOISE.search(line)
    )
    return ExportCheck(build, marked, errors, _listening(port))


def _contains(path: Path, markers: tuple[bytes, ...]) -> bool:
    keep = max(len(marker) for marker in markers)
    tail = b""
    with path.open("rb") as handle:
        while chunk := handle.read(_CHUNK):
            window = tail + chunk
            if any(marker in window for marker in markers):
                return True
            tail = window[-keep:]
    return False


def _listening(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.5):
            return True
    except OSError:
        return False
