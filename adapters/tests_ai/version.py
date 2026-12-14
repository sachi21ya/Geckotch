"""VersionPort on git and Godot: the steps of r6/duel/run2.sh for one game version (ADR-0083).

``git archive`` of the commit (no .git), ``godot --headless --import`` once, and
``godot --headless --script res://ai_tests/run.gd`` with a time limit, its output and a
last line ``NP_EXIT <code>`` in one log. Every Godot gets user:// under a folder of its own
(``godot_environment``), never the player's.
"""

from __future__ import annotations

import subprocess
import tarfile
from collections.abc import Mapping, Sequence
from pathlib import Path

from adapters.device_godot.launcher import godot_environment
from adapters.tests_gut.runner import kill_tree
from core.loop.codes import END, TIMED_OUT
from core.ports_loop import VersionError

GIT_TIMEOUT_S = 600.0
CHUNK = 1 << 16
PROJECT_FILE = "project.godot"
LEFT_OUT = "addons/nightplay/"  # NightPlay's own addon is taken out of every tree


class GodotVersions:
    def __init__(
        self, executable: Path, environ: Mapping[str, str], run_args: Sequence[str] = ()
    ) -> None:
        self._executable = executable
        self._environ = environ
        # Godot's own flags on each run of the tests, not the import (bet E's --language, ADR-0118)
        self._run_args = tuple(run_args)

    def export(self, repo: Path, ref: str, dest: Path) -> None:
        dest.mkdir(parents=True, exist_ok=True)
        command = ["git", "-C", str(repo), "archive", "--format=tar", ref]
        try:
            process = subprocess.Popen(
                command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL
            )
        except OSError as error:
            raise VersionError(f"git: {error}") from error
        assert process.stdout is not None
        assert process.stderr is not None
        try:
            with tarfile.open(fileobj=process.stdout, mode="r|") as archive:
                archive.extractall(dest, filter="tar")
            # tarfile stops at the end marker, but git pads the tar to whole 10240-byte records
            # after it: read to the end, or git, still writing the padding into a closed pipe,
            # ends with no message (EPIPE; rplacebo 11/26, ADR-0083 addendum).
            while process.stdout.read(CHUNK):
                pass
        except (tarfile.TarError, OSError) as error:
            err = process.stderr.read()
            process.kill()
            code = process.wait()
            raise VersionError(_failed(repo, ref, code, err, str(error))) from error
        finally:
            process.stdout.close()
        err = process.stderr.read()
        process.stderr.close()
        code = process.wait(timeout=GIT_TIMEOUT_S)
        if code != 0:
            raise VersionError(_failed(repo, ref, code, err, ""))

    def project_dirs(self, repo: Path, ref: str) -> list[str]:
        command = ["git", "-C", str(repo), "ls-tree", "-r", "--name-only", ref]
        try:
            done = subprocess.run(
                command, capture_output=True, text=True, check=False, timeout=GIT_TIMEOUT_S
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise VersionError(f"git: {error}") from error
        if done.returncode != 0:
            raise VersionError(f"{repo} {ref}: {done.stderr.strip()}")
        found = set()
        for name in done.stdout.splitlines():
            if name.startswith(LEFT_OUT) or "/" + LEFT_OUT in name:
                continue
            if name == PROJECT_FILE:
                found.add(".")
            elif name.endswith("/" + PROJECT_FILE):
                found.add(name[: -len(PROJECT_FILE) - 1])
        return sorted(found)

    def import_once(self, game: Path, log: Path, user_dir: Path, timeout_s: float) -> int | None:
        command = [str(self._executable), "--headless", "--path", str(game), "--import"]
        return self._limited(command, log, user_dir, timeout_s)

    def check(
        self, game: Path, script: str, log: Path, user_dir: Path, timeout_s: float
    ) -> int | None:
        command = [str(self._executable), "--headless", "--path", str(game), "--check-only",
                   "--script", script]  # fmt: skip
        return self._limited(command, log, user_dir, timeout_s)

    def run(self, game: Path, script: str, log: Path, user_dir: Path, timeout_s: float) -> int:
        command = [str(self._executable), "--headless", *self._run_args, "--path", str(game),
                   "--script", script]  # fmt: skip
        code = self._limited(command, log, user_dir, timeout_s)
        code = TIMED_OUT if code is None else code
        with log.open("a", encoding="utf-8") as out:
            out.write(f"\n{END} {code}\n")
        return code

    def _limited(
        self, command: list[str], log: Path, user_dir: Path, timeout_s: float
    ) -> int | None:
        log.parent.mkdir(parents=True, exist_ok=True)
        env = godot_environment(user_dir, self._environ)
        with log.open("wb") as out:
            try:
                process = subprocess.Popen(
                    command, stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=env
                )
            except OSError as error:
                raise VersionError(f"cannot start Godot: {error}") from error
            try:
                return process.wait(timeout=timeout_s)
            except subprocess.TimeoutExpired:
                kill_tree(process)
                return None


def _failed(repo: Path, ref: str, code: int, err: bytes, error: str) -> str:
    """What a failed git archive says: its exit code always, and its own words, or the
    extraction's, or that git said nothing (a failure is never logged without words)."""
    said = err.decode("utf-8", errors="replace").strip() or error or "no message from git"
    return f"{repo} {ref}: git archive (exit {code}): {said}"
