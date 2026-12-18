"""VersionPort on git and Godot: the steps of r6/duel/run2.sh for one game version (ADR-0083).

``git archive`` of the commit (no .git), ``godot --headless --import`` once, and
``godot --headless --script res://ai_tests/run.gd`` with a time limit, its output and a
last line ``NP_EXIT <code>`` in one log. Every Godot gets user:// under a folder of its own
(``godot_environment``), never the player's.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tarfile
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import IO

from adapters.device_godot.launcher import godot_environment
from adapters.tests_ai.watch import wait_watching
from adapters.tests_gut.runner import kill_tree
from core.loop.codes import END, TIMED_OUT
from core.loop.stall import QUIET_S, STALLED
from core.ports_loop import Exported, VersionError

GIT_TIMEOUT_S = 600.0
CHUNK = 1 << 16
SAID_LINES = 5  # of a failed git archive's stderr
PROJECT_FILE = "project.godot"
LEFT_OUT = "addons/nightplay/"  # NightPlay's own addon is taken out of every tree
SMUDGE_FAILED = re.compile(r"smudge filter lfs failed", re.IGNORECASE)  # git's own words
SKIP_SMUDGE = {"GIT_LFS_SKIP_SMUDGE": "1"}  # git LFS gives the pointers, fetching nothing


class GodotVersions:
    def __init__(
        self,
        executable: Path,
        environ: Mapping[str, str],
        run_args: Sequence[str] = (),
        *,
        git: Sequence[str] = ("git",),
    ) -> None:
        self._executable = executable
        self._git = tuple(git)  # a test's stand-in
        self._environ = environ
        # Godot's own flags on each run of the tests, not the import (bet E's --language, ADR-0118)
        self._run_args = tuple(run_args)

    def export(self, repo: Path, ref: str, dest: Path) -> Exported:
        code, err, error = self._archive(repo, ref, dest)
        if code == 0 and not error:
            return Exported(_text(err))
        if not SMUDGE_FAILED.search(_text(err)):
            raise VersionError(_failed(repo, ref, code, err, error))
        # git LFS could not give a file's contents (only its pointer is in the repository), and
        # git archive stopped there with exit 128: no version could be measured. The
        # tree is made again with the pointers, and the export says so (ADR-0160).
        shutil.rmtree(dest, ignore_errors=True)
        again, said, error = self._archive(repo, ref, dest, {**os.environ, **SKIP_SMUDGE})
        if again != 0 or error:
            raise VersionError(_failed(repo, ref, again, said, error))
        return Exported(_text(err + said), pointers=True)

    def _archive(
        self, repo: Path, ref: str, dest: Path, env: Mapping[str, str] | None = None
    ) -> tuple[int, bytes, str]:
        """git archive of ``ref`` extracted under ``dest``: its exit code, its stderr, and the
        extraction's error ("" when it read the tar to its end). ``env``: git's, else ours."""
        dest.mkdir(parents=True, exist_ok=True)
        command = [*self._git, "-C", str(repo), "archive", "--format=tar", ref]
        # stderr goes to a file, not a pipe: git LFS files missing make git warn on it (16 KB in
        # one trial), and a pipe read only after the tar filled, stopped git and D with it
        # (ADR-0148 addendum 2)
        with tempfile.TemporaryFile() as said:
            try:
                process = subprocess.Popen(
                    command, stdout=subprocess.PIPE, stderr=said, stdin=subprocess.DEVNULL, env=env
                )
            except OSError as error:
                raise VersionError(f"git: {error}") from error
            assert process.stdout is not None
            try:
                with tarfile.open(fileobj=process.stdout, mode="r|") as archive:
                    archive.extractall(dest, filter="tar")
                # tarfile stops at the end marker, but git pads the tar to whole 10240-byte
                # records after it: read to the end, or git, still writing the padding into a
                # closed pipe, ends with no message (EPIPE; rplacebo 11/26, ADR-0083 addendum).
                while process.stdout.read(CHUNK):
                    pass
            except (tarfile.TarError, OSError) as error:
                process.kill()
                return process.wait(), _read(said), str(error) or type(error).__name__
            finally:
                process.stdout.close()
            code = process.wait(timeout=GIT_TIMEOUT_S)
            return code, _read(said), ""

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
        code = self._limited(command, log, user_dir, timeout_s, watch=script)
        code = TIMED_OUT if code is None else code
        with log.open("a", encoding="utf-8") as out:
            out.write(f"\n{END} {code}\n")
        return code

    def _limited(
        self, command: list[str], log: Path, user_dir: Path, timeout_s: float, watch: str = ""
    ) -> int | None:
        """``watch``: the runner script whose stop at a script error ends the run early
        (ADR-0154); a stalled run says so in its log and counts as stopped."""
        log.parent.mkdir(parents=True, exist_ok=True)
        env = godot_environment(user_dir, self._environ)
        with log.open("wb") as out:
            try:
                process = subprocess.Popen(
                    command, stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=env
                )
            except OSError as error:
                raise VersionError(f"cannot start Godot: {error}") from error
            if watch:
                code, stopped = wait_watching(process, log, timeout_s, runner=watch)
                if stopped:
                    out.write(f"\n{STALLED} {QUIET_S:g}\n".encode())
                return code
            try:
                return process.wait(timeout=timeout_s)
            except subprocess.TimeoutExpired:
                kill_tree(process)
                return None


def _read(said: IO[bytes]) -> bytes:
    said.seek(0)
    return said.read()


def _text(said: bytes) -> str:
    return said.decode("utf-8", errors="replace")


def _failed(repo: Path, ref: str, code: int, err: bytes, error: str) -> str:
    """What a failed git archive says: its exit code always, and its own words, or the
    extraction's, or that git said nothing (a failure is never logged without words). Of many
    lines, the first few and how many there were: the words are echoed."""
    said_lines = err.decode("utf-8", errors="replace").splitlines()
    lines = [line for line in said_lines if line.strip()]
    said = "\n".join(lines[:SAID_LINES]) or error or "no message from git"
    if len(lines) > SAID_LINES:
        said += f"\n... ({len(lines)} lines)"
    return f"{repo} {ref}: git archive (exit {code}): {said}"
