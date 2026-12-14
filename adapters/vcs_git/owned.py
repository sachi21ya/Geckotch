"""git on folders NightPlay made for itself: its private clone and that clone's worktrees.

When one of them was made by another Windows account (an administrator's process), git
refuses it for the person ("dubious ownership") and the check stopped at once (11/27). Each
call names that one folder safe with ``-c safe.directory=<folder>``; git's own settings are
not changed, and the person's repository is never named.
"""

from __future__ import annotations

from pathlib import Path


def safe(*folders: Path) -> list[str]:
    """The arguments that go before ``-C`` for git to trust ``folders`` in this call."""
    out: list[str] = []
    for folder in folders:
        out += ["-c", f"safe.directory={folder.resolve().as_posix()}"]
    return out
