"""A clone of the game's repository that is NightPlay's own (ADR-0050).

`nightplay twin --base` compares two commits of the person's game. Its checkouts are
worktrees of this clone, not of the game's repository: nothing is registered in the
game's `.git`, and no branch of the game is made or moved. The clone shares the game's
objects (`git clone --local`), so it costs little room.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from adapters.vcs_git.owned import safe
from core.ports import WorkspaceError

GIT_TIMEOUT_S = 300


class PrivateClone:
    def __init__(self, source: Path, place: Path) -> None:
        self._source = source
        self.place = place

    @staticmethod
    def toplevel(folder: Path) -> Path:
        """The repository ``folder`` is in."""
        return Path(_git(folder, "rev-parse", "--show-toplevel")).resolve()

    def resolve(self, ref: str) -> str:
        """The commit ``ref`` names in the game's repository."""
        return _git(self._source, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")

    def pin(self, name: str, commit: str) -> None:
        """Make the clone's branch ``name`` point at ``commit``, cloning or fetching first."""
        if not (self.place / ".git").exists():
            self.place.parent.mkdir(parents=True, exist_ok=True)
            _git(
                self.place.parent,
                "clone",
                "--quiet",
                "--no-checkout",
                "--local",
                str(self._source),
                str(self.place),
            )
        _git(self.place, "fetch", "--quiet", str(self._source), commit, owned=True)
        _git(self.place, "branch", "--force", "--quiet", name, commit, owned=True)


def _git(where: Path, *args: str, owned: bool = False) -> str:
    """``owned``: ``where`` is NightPlay's own clone (owned.py)."""
    try:
        done = subprocess.run(
            ["git", *(safe(where) if owned else []), "-C", str(where), *args],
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
        raise WorkspaceError(f"git {' '.join(args)}: {detail[-1] if detail else done.returncode}")
    return done.stdout.strip()
