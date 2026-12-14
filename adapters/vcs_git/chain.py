"""ChainPort on git: a chain of one-commit changes inside NightPlay's own clone (ADR-0067).

Each source's commit is fetched under ``refs/nightplay-bisect/src/`` of the clone (never a
branch of the source), put on the base with ``cherry-pick --no-commit`` in a worktree of
the clone that is removed afterwards, and committed under the source's name. The chain is
the clone's branch ``nightplay-bisect/<name>``.
"""

from __future__ import annotations

import shutil
from collections.abc import Sequence
from pathlib import Path

from adapters.vcs_git.clone import PrivateClone, _git
from core.bisect.chain import ChainSource
from core.ports import WorkspaceError

BRANCH_PREFIX = "nightplay-bisect/"
SOURCE_REFS = "refs/nightplay-bisect/src/"
WHO = ("-c", "user.name=NightPlay", "-c", "user.email=nightplay@localhost")


class GitChain:
    def __init__(self, repository: Path, place: Path) -> None:
        self._clone = PrivateClone(repository, place)
        self.place = place

    def build(self, base: str, sources: Sequence[ChainSource], branch: str) -> tuple[str, ...]:
        start = self._clone.resolve(base)
        self._clone.pin(f"{BRANCH_PREFIX}{branch}", start)
        refs = []
        for source in sources:
            local = f"{SOURCE_REFS}{source.name.replace('/', '-')}"
            ref = source.ref if source.ref.startswith("refs/") else f"refs/heads/{source.ref}"
            _git(self.place, "fetch", "--quiet", str(source.repository), f"+{ref}:{local}")
            refs.append(local)
        work = self.place.parent / f"chain-{branch.replace('/', '-')}"
        _remove(self.place, work)
        _git(self.place, "worktree", "add", "--force", "--detach", str(work), start)
        commits = [start]
        try:
            for source, ref in zip(sources, refs, strict=True):
                try:
                    _git(work, *WHO, "cherry-pick", "--no-commit", ref)
                except WorkspaceError as error:
                    after = sources[len(commits) - 2].name if len(commits) > 1 else "the base"
                    raise WorkspaceError(
                        f"{source.name} does not apply after {after}: {error}"
                    ) from error
                _git(work, *WHO, "commit", "--quiet", "--allow-empty", "-m", source.name)
                commits.append(_git(work, "rev-parse", "HEAD"))
            _git(self.place, "branch", "--force", f"{BRANCH_PREFIX}{branch}", commits[-1])
        finally:
            _remove(self.place, work)
        return tuple(commits)


def branches(repository: Path, prefix: str) -> tuple[str, ...]:
    """The branches of ``repository`` whose names start with ``prefix`` (e.g. ``benign/``)."""
    listed = _git(repository, "for-each-ref", "--format=%(refname:short)", f"refs/heads/{prefix}")
    return tuple(sorted(line for line in listed.splitlines() if line.strip()))


def _remove(clone: Path, work: Path) -> None:
    if work.exists():
        try:
            _git(clone, "worktree", "remove", "--force", str(work))
        except WorkspaceError:
            shutil.rmtree(work, ignore_errors=True)
    _git(clone, "worktree", "prune")
