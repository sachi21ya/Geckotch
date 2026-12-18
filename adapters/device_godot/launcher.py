"""Start a Godot process, keep its output in files and read errors from them (ADR-0016).

Godot prints an error as a line starting "ERROR:" or "SCRIPT ERROR:" followed by
indented "at:" lines; one entry covers both. Lines after the addon's quit marker
(printed on both streams) are not read: the engine reports leaks on every normal exit.
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from core.model import LogEntry, LogLevel
from core.ports import ClockPort

QUIT_MARKER = "NIGHTPLAY_QUIT"
_ERROR_PREFIXES = ("ERROR:", "SCRIPT ERROR:", "USER ERROR:", "USER SCRIPT ERROR:")
_WARNING_PREFIXES = ("WARNING:", "USER WARNING:", "SCRIPT WARNING:")
_POLL_S = 0.05

# The only variables a Godot NightPlay starts is given (ADR-0159): another person's game may
# read any of them (OS.get_environment), so keys and tokens stay out. Names are compared
# upper-cased, as Windows does, and passed as they were spelled.
GODOT_ENV_ALLOWED = frozenset(
    {
        # Windows itself and the C runtime
        "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "OS", "PATH", "PATHEXT",
        "TEMP", "TMP", "DRIVERDATA",
        # where programs and shared data are (graphics drivers, the Vulkan loader)
        "PROGRAMDATA", "ALLUSERSPROFILE", "PUBLIC",
        "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432",
        "COMMONPROGRAMFILES", "COMMONPROGRAMFILES(X86)", "COMMONPROGRAMW6432",
        # the CPU, which Godot reads for its thread pool
        "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE", "PROCESSOR_IDENTIFIER",
        "PROCESSOR_LEVEL", "PROCESSOR_REVISION",
    }
)  # fmt: skip
# The product's own, read by the add-on (godot_addon/twin): NIGHTPLAY_TWIN_*.
GODOT_ENV_PREFIXES = ("NIGHTPLAY_TWIN_",)


def godot_environment(user_dir: Path, environ: Mapping[str, str] | None = None) -> dict[str, str]:
    """The environment for a Godot whose user:// lives under ``user_dir`` (ADR-0018, 0023).

    Godot puts user:// under %APPDATA% (and its cache under %LOCALAPPDATA%), read from
    the environment: pointing them at a folder of the run keeps parallel games apart
    and the player's own files (save.cfg, settings.cfg) untouched. Every Godot that
    NightPlay starts (the game, an import, an export and its build, the game's tests)
    gets one; none may write to the real %APPDATA%. Of ``environ`` (the running one when
    None) only the allowed variables are kept (ADR-0159).
    """
    user_dir.mkdir(parents=True, exist_ok=True)
    given = os.environ if environ is None else environ
    env = {key: value for key, value in given.items() if _allowed(key)}
    env["APPDATA"] = str(user_dir)
    env["LOCALAPPDATA"] = str(user_dir / "local")
    return env


def _allowed(name: str) -> bool:
    upper = name.upper()
    return upper in GODOT_ENV_ALLOWED or upper.startswith(GODOT_ENV_PREFIXES)


def free_port() -> int:
    """A port nobody listens on right now (the game binds it a moment later)."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        port: int = probe.getsockname()[1]
        return port


@dataclass
class _Stream:
    path: Path
    source: str
    offset: int = 0
    rest: str = ""
    pending: LogEntry | None = None
    quit_seen: bool = False  # the addon prints the marker on both streams


class LogReader:
    """Reads new lines from the output files and turns errors and warnings into entries."""

    def __init__(self, stdout: Path, stderr: Path) -> None:
        self._streams = (_Stream(stdout, "stdout"), _Stream(stderr, "stderr"))

    @property
    def quit_seen(self) -> bool:
        return all(stream.quit_seen for stream in self._streams)

    def read(self, *, final: bool = False) -> list[LogEntry]:
        entries: list[LogEntry] = []
        for stream in self._streams:
            entries.extend(self._read(stream, final=final))
        return entries

    def _read(self, stream: _Stream, *, final: bool) -> list[LogEntry]:
        if not stream.path.exists():
            return []
        with stream.path.open("rb") as handle:
            handle.seek(stream.offset)
            data = handle.read()
        stream.offset += len(data)
        text = stream.rest + data.decode("utf-8", errors="replace")
        lines = text.split("\n")
        stream.rest = "" if final else lines.pop()
        out: list[LogEntry] = []
        for raw in lines:
            line = raw.rstrip("\r")
            if stream.quit_seen:
                break
            if line.strip() == QUIT_MARKER:
                stream.quit_seen = True
                break
            if stream.pending is not None and line.startswith((" ", "\t")) and line.strip():
                pending = stream.pending
                stream.pending = LogEntry(
                    pending.level, f"{pending.message}\n{line.strip()}", pending.source
                )
                continue
            if stream.pending is not None:
                out.append(stream.pending)
                stream.pending = None
            level = _level(line)
            if level is not None:
                stream.pending = LogEntry(level, line.strip(), stream.source)
        # An error is complete once the next line has started and is not one of its
        # indented "at:" lines.
        if stream.pending is not None and (
            final or stream.quit_seen or not stream.rest[:1].isspace()
        ):
            out.append(stream.pending)
            stream.pending = None
        return out


def _level(line: str) -> LogLevel | None:
    stripped = line.lstrip()
    if stripped.startswith(_ERROR_PREFIXES):
        return LogLevel.ERROR
    if stripped.startswith(_WARNING_PREFIXES):
        return LogLevel.WARNING
    return None


class _Process(Protocol):
    """``subprocess.Popen``, or a process on a hidden desktop (ADR-0087)."""

    pid: int

    def poll(self) -> int | None: ...

    def wait(self, timeout: float | None = None) -> int: ...

    def kill(self) -> None: ...


class GodotProcess:
    def __init__(
        self,
        command: Sequence[str],
        log_dir: Path,
        clock: ClockPort,
        *,
        user_dir: Path,
        desktop: str = "",
    ) -> None:
        """``desktop``: the name of a hidden desktop to start it on (ADR-0087); "" for the
        person's own."""
        self.command = list(command)
        self.log_dir = log_dir
        self._clock = clock
        log_dir.mkdir(parents=True, exist_ok=True)
        self.stdout_path = log_dir / "godot_stdout.log"
        self.stderr_path = log_dir / "godot_stderr.log"
        self._out = self.stdout_path.open("wb")
        self._err = self.stderr_path.open("wb")
        self._process: _Process
        if desktop:
            from adapters.host_system.desktop import start_on_desktop

            self._process = start_on_desktop(self.command, desktop=desktop,
                                             env=godot_environment(user_dir),
                                             stdout=self._out, stderr=self._err)  # fmt: skip
        else:
            self._process = subprocess.Popen(
                self.command,
                stdout=self._out,
                stderr=self._err,
                stdin=subprocess.DEVNULL,
                env=godot_environment(user_dir),
            )
        self.logs = LogReader(self.stdout_path, self.stderr_path)

    @property
    def exit_code(self) -> int | None:
        return self._process.poll()

    def running(self) -> bool:
        return self._process.poll() is None

    def wait_exit(self, grace_s: float) -> bool:
        """Wait up to ``grace_s`` for the process to end. True when it has ended."""
        end = self._clock.monotonic() + grace_s
        while self.running() and self._clock.monotonic() < end:
            self._clock.sleep(_POLL_S)
        return not self.running()

    def stop(self, grace_s: float) -> int:
        """Wait for the process to end by itself, then kill it."""
        end = self._clock.monotonic() + grace_s
        while self.running() and self._clock.monotonic() < end:
            self._clock.sleep(_POLL_S)
        if self.running():
            self.kill_tree()
        code = self._process.wait()
        self._out.close()
        self._err.close()
        return code

    def kill_tree(self) -> None:
        """Kill the process and its children.

        On Windows the *_console.exe build is a wrapper that starts the real Godot as a
        child; killing the wrapper alone would leave the game running.
        """
        if sys.platform == "win32":
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(self._process.pid)],
                capture_output=True,
                check=False,
            )
        if self.running():
            self._process.kill()
