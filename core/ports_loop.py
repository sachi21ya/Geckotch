"""Ports of the test writer and its gate (ADR-0076, ADR-0083, ADR-0088).

Taken from loop-harness 614ef9e's ``core/ports_loop.py``: only what ``nightplay write`` and
``nightplay write-gate`` use, as it was there. The same rules hold as in ``core/ports.py``:
synchronous Protocols, implemented by adapters without inheriting.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, runtime_checkable


class MakeError(Exception):
    """A trial worktree, the make agent or a gate command could not be started (ADR-0076)."""


@dataclass(frozen=True)
class Finished:
    """How a process with a time limit ended: its exit code, or None when it was killed."""

    exit_code: int | None
    seconds: float

    @property
    def timed_out(self) -> bool:
        return self.exit_code is None


class AgentPort(Protocol):
    """A coding agent with a role's tools, run in one folder (the make stage, ADR-0076)."""

    def run(self, prompt: str, *, cwd: Path, transcript: Path, timeout_s: float) -> Finished:
        """Its whole transcript is written to ``transcript``. Raises MakeError."""
        ...


class VersionError(Exception):
    """A game version could not be made into a tree, or Godot could not be started."""


class CompileError(VersionError):
    """The game or its tests did not compile, so no test ran (Unity's -runTests, which imports
    and compiles before it runs: ADR-0161 addendum 6)."""


@runtime_checkable
class ImportInRunPort(Protocol):
    """An engine whose test run imports the project itself (Unity's -runTests): a version's
    tree is only made ready for it, with no import of its own before (ADR-0161 addendum 6)."""

    def prime(self, game: Path, *, move: bool = False) -> None:
        """The last good import's cache put into ``game``, when it has none; ``move``: its
        tree is done with, so it may be moved rather than copied (ADR-0161 addendum 8)."""
        ...


@runtime_checkable
class WarmLibraryPort(Protocol):
    """An engine whose import cache is kept per game between two D runs, the next D's import
    starting from it (Unity's Library: ADR-0161 addendum 10)."""

    def warm(self, game: Path, home: Path) -> bool:
        """The cache kept in ``home`` moved into ``game`` when ``game`` has none and it was made
        by this engine's version for this project's: True when it was."""
        ...

    def keep(self, home: Path, limit_bytes: int) -> bool:
        """The last good import's cache moved into ``home``, in place of the one there, when it
        is no larger than ``limit_bytes``: True when it was."""
        ...


@dataclass(frozen=True)
class Exported:
    """A version made into a tree: what git warned of on the way (git LFS files missing), empty
    when nothing, and whether the tree was made with git LFS files left as their pointers, their
    contents missing (ADR-0160)."""

    warned: str = ""
    pointers: bool = False


class VersionPort(Protocol):
    """One commit of a game made into a tree and run headless (``observe-run``, ADR-0083)."""

    def export(self, repo: Path, ref: str, dest: Path) -> Exported:
        """The files of ``ref`` (``git archive``, no .git) written under ``dest``. When git LFS
        could not give a file's contents, the tree is made again with the pointers (ADR-0160).

        Raises VersionError."""
        ...

    def project_dirs(self, repo: Path, ref: str) -> list[str]:
        """The folders of ``ref`` that hold a project.godot ("." at the top), sorted.

        Raises VersionError."""
        ...

    def import_once(self, game: Path, log: Path, user_dir: Path, timeout_s: float) -> int | None:
        """``godot --headless --import`` once, its output in ``log``: the exit code, or None
        when it was stopped at ``timeout_s``. Raises VersionError when Godot cannot start."""
        ...

    def check(
        self, game: Path, script: str, log: Path, user_dir: Path, timeout_s: float
    ) -> int | None:
        """``godot --headless --check-only --script <script>``: the script parsed (0), or
        not; None when it was stopped at ``timeout_s`` (the write gate, ADR-0088)."""
        ...

    def run(self, game: Path, script: str, log: Path, user_dir: Path, timeout_s: float) -> int:
        """``godot --headless --script <script>``, its output in ``log``, then a last line
        ``NP_EXIT <code>`` (124 when it was stopped at ``timeout_s``): the code.

        user:// is ``user_dir``. Raises VersionError when Godot cannot start."""
        ...


class ChangeTextPort(Protocol):
    """The person's repository as ``nightplay diff`` reads it (ADR-0142): read only."""

    def toplevel(self, folder: Path) -> Path:
        """The repository ``folder`` is in. Raises VersionError."""
        ...

    def resolve(self, repo: Path, ref: str) -> str:
        """The commit ``ref`` names (its whole sha1). Raises VersionError."""
        ...

    def diff_text(self, repo: Path, base: str, head: str) -> str:
        """``git diff <base> <head>``, as text. Raises VersionError."""
        ...
