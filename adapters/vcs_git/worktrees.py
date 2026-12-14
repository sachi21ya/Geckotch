"""WorkspacePort and ChangesPort on git (G7, ADR-0020; ADR-0025).

Each name gets its own folder under ``folder``, checked out detached so that no branch
is locked by the eval: the game's own worktrees can still switch to and rebase the
bug branches. A folder that already exists is reused and moved to the new commit;
files git does not track (the import cache, checkpoints, runs) stay.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from adapters.vcs_git.owned import safe
from core.model import FileChange, Workspace
from core.ports import WorkspaceError

GIT_TIMEOUT_S = 300
# A change of more files than this is not read file by file: it is not a small change.
MAX_CHANGED_FILES = 200


class GitWorktrees:
    def __init__(self, repository: Path, folder: Path, *, owned: bool = False) -> None:
        """``owned``: the repository is NightPlay's own clone, so it and the worktrees are
        named safe for git in each call (owned.py)."""
        self._repository = repository
        self._folder = folder
        self._owned = owned

    def prepare(self, name: str, ref: str) -> Workspace:
        commit = self._git(self._repository, "rev-parse", "--verify", f"{ref}^{{commit}}")
        path = self._folder / name
        if (path / ".git").exists():
            self._git(path, "checkout", "-q", "--detach", "--force", commit)
        else:
            self._folder.mkdir(parents=True, exist_ok=True)
            self._git(self._repository, "worktree", "prune")
            self._git(
                self._repository, "worktree", "add", "-q", "--detach", "--force", str(path), commit
            )
        head = self._git(path, "rev-parse", "HEAD")
        if head != commit:
            raise WorkspaceError(f"{path} is at {head}, not {commit}")
        return Workspace(path, commit)

    def changes(self, base: str, ref: str) -> tuple[FileChange, ...]:
        names = self._git(self._repository, "diff", "--no-renames", "--name-only", "-z", base, ref)
        paths = [path for path in names.split("\0") if path]
        if len(paths) > MAX_CHANGED_FILES:
            return tuple(FileChange(path, None, None) for path in paths)
        out: list[FileChange] = []
        for path in paths:
            old = self._blob(base, path)
            new = self._blob(ref, path)
            binary = isinstance(old, bytes) or isinstance(new, bytes)
            out.append(
                FileChange(
                    path,
                    old if isinstance(old, str) else None,
                    new if isinstance(new, str) else None,
                    binary,
                )
            )
        return tuple(out)

    def _blob(self, ref: str, path: str) -> str | bytes | None:
        """A file at a ref: its text, its bytes when it is not text, None when not there."""
        try:
            done = subprocess.run(
                [
                    "git",
                    *self._safe(self._repository),
                    "-C",
                    str(self._repository),
                    "show",
                    f"{ref}:{path}",
                ],
                capture_output=True,
                check=False,
                timeout=GIT_TIMEOUT_S,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise WorkspaceError(f"git show {ref}:{path}: {error}") from error
        if done.returncode != 0:
            return None
        if b"\0" in done.stdout:
            return done.stdout
        try:
            return done.stdout.decode("utf-8")
        except UnicodeDecodeError:
            return done.stdout

    def _safe(self, where: Path) -> list[str]:
        return safe(self._repository, where) if self._owned else []

    def _git(self, where: Path, *args: str) -> str:
        try:
            done = subprocess.run(
                ["git", *self._safe(where), "-C", str(where), *args],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
                timeout=GIT_TIMEOUT_S,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise WorkspaceError(f"git {' '.join(args)}: {error}") from error
        if done.returncode != 0:
            detail = (done.stderr or done.stdout).strip().splitlines()
            raise WorkspaceError(
                f"git {' '.join(args)}: {detail[-1] if detail else done.returncode}"
            )
        return done.stdout.strip()


def put_back(checkout: Path, commit: str, path: Path) -> bool:
    """Give ``path`` (in ``checkout``) the content ``commit`` has; False if it has none.

    The import of a version may change files git tracks (an editor plugin writing into
    project.godot, ADR-0070); the version is run as its commit has it.
    """
    relative = path.resolve().relative_to(checkout.resolve()).as_posix()
    try:
        done = subprocess.run(
            # a worktree of NightPlay's own clone (owned.py)
            [
                "git",
                *safe(checkout),
                "-C",
                str(checkout),
                "checkout",
                "--quiet",
                commit,
                "--",
                relative,
            ],
            capture_output=True,
            text=True,
            check=False,
            timeout=GIT_TIMEOUT_S,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return done.returncode == 0
