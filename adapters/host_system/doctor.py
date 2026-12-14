"""DoctorPort on this PC (ADR-0102): short commands, the disk's room, a port for the page."""

from __future__ import annotations

import shutil
import socket
import subprocess
from collections.abc import Sequence
from pathlib import Path

LIMIT_S = 30.0  # a version or a rev-parse; more is a command that hangs


class SystemDoctor:
    def run(self, command: Sequence[str]) -> tuple[int, str]:
        try:
            done = subprocess.run(list(command), capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", timeout=LIMIT_S,
                                  stdin=subprocess.DEVNULL, check=False)  # fmt: skip
        except (OSError, subprocess.TimeoutExpired) as error:
            return -1, str(error)
        return done.returncode, (done.stdout or "") + (done.stderr or "")

    def free_bytes(self, folder: Path) -> int:
        here = folder
        while not here.exists() and here != here.parent:
            here = here.parent  # a folder made later: the disk it would be on
        return shutil.disk_usage(here).free

    def can_listen(self) -> bool:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                sock.bind(("127.0.0.1", 0))
                sock.listen(1)
        except OSError:
            return False
        return True
