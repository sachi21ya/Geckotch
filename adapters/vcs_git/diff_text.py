"""ChangeTextPort on git (ADR-0142): the repository's top, a ref's commit, and the diff between two
commits, read without touching the person's working tree.

The diff is git's own, as the measured sets took it (``git diff np-base v``), with the color,
external diff tools, text conversion and prefix settings of a person's config turned off, so
it has the shape the writer was given."""

from __future__ import annotations

import subprocess
from pathlib import Path

from core.ports_loop import VersionError

GIT_TIMEOUT_S = 600.0


class GitDiffText:
    def toplevel(self, folder: Path) -> Path:
        return Path(_git(folder, "rev-parse", "--show-toplevel").strip()).resolve()

    def resolve(self, repo: Path, ref: str) -> str:
        try:
            return _git(repo, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}").strip()
        except VersionError as error:  # --quiet: git says nothing of a ref it does not know
            raise VersionError(f"no commit named {ref} in {repo}") from error

    def diff_text(self, repo: Path, base: str, head: str) -> str:
        return _git(repo, "diff", "--no-color", "--no-ext-diff", "--no-textconv",
                    "--src-prefix=a/", "--dst-prefix=b/", base, head, "--")  # fmt: skip


def _git(where: Path, *args: str) -> str:
    command = ["git", "-C", str(where), *args]
    try:
        done = subprocess.run(command, capture_output=True, check=False, timeout=GIT_TIMEOUT_S,
                              stdin=subprocess.DEVNULL)  # fmt: skip
    except (OSError, subprocess.TimeoutExpired) as error:
        raise VersionError(f"git: {error}") from error
    if done.returncode != 0:
        said = done.stderr.decode("utf-8", errors="replace").strip() or "no message from git"
        raise VersionError(f"git {' '.join(args[:2])} in {where} (exit {done.returncode}): {said}")
    return done.stdout.decode("utf-8", errors="replace")
