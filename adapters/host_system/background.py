"""BackgroundPort backed by the operating system (ADR-0065).

On Windows the process gets no window and its own process group, and asks to leave the
caller's job, so it is not ended with an MCP server that a client closes. Where leaving
the job is not allowed, it starts inside it.
"""

from __future__ import annotations

import os
import subprocess
from collections.abc import Sequence
from pathlib import Path
from typing import IO

_NEW_PROCESS_GROUP = 0x00000200
_NO_WINDOW = 0x08000000
_BREAKAWAY_FROM_JOB = 0x01000000


class SystemBackground:
    def start(self, command: Sequence[str], *, log: Path, cwd: Path) -> int:
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("ab") as out:
            if os.name != "nt":
                return _popen(command, out, cwd, 0)
            flags = _NEW_PROCESS_GROUP | _NO_WINDOW
            try:
                return _popen(command, out, cwd, flags | _BREAKAWAY_FROM_JOB)
            except PermissionError:
                return _popen(command, out, cwd, flags)

    def alive(self, pid: int) -> bool:
        if pid <= 0:
            return False
        if os.name == "nt":
            from adapters.host_system.windows import running

            return running(pid)
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        return True


def _popen(command: Sequence[str], out: IO[bytes], cwd: Path, flags: int) -> int:
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
    process = subprocess.Popen(
        list(command),
        cwd=cwd,
        stdin=subprocess.DEVNULL,
        stdout=out,
        stderr=subprocess.STDOUT,
        env=env,
        creationflags=flags,
        start_new_session=os.name != "nt",  # elsewhere: its own session, not ended with ours
        close_fds=True,
    )
    return int(process.pid)
