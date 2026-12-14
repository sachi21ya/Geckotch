"""``nightplay bisect``: G2's chain, and what its bisection is made of (ADR-0067, ADR-0068).

``chain``: seven harmless changes and one bug, drawn by a seed, put on a base as eight
commits inside NightPlay's own clone; the order goes to ``chain.json``. The bisection
itself is ``apps/cli/bisect_run.py``; its report ``apps/cli/bisect_report.py``.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol

from adapters.vcs_git import GitChain
from adapters.vcs_git.chain import BRANCH_PREFIX, branches
from apps.cli.run import ExitCode
from apps.cli.twin_quick import GLUE, default_place
from core.bisect.chain import ChainError, ChainSource, pick_chain, short
from core.explore.model import Signature
from core.i18n import Msg, t
from core.model import FileChange
from core.ports import WorkspaceError

FOLDER = "bisect"
MEANING = ("walk-speed", "tension-rate", "pay-base", "lock-confirm")  # redteam-14 G2
HARMLESS_PREFIX = "benign/"
CHAIN_FILE = "chain.json"


@dataclass(frozen=True)
class ChainOptions:
    repository: Path  # the game's repository: the base and the bug come from here
    bug: str
    harmless: Path  # the repository of the harmless changes (benign/*)
    base: str
    seed: int
    work: Path | None = None
    # The folder with the working copy's nightplay/ (checkpoints included); every
    # checkout of the chain gets it, as twin --base does (ADR-0050). None: repository.
    project: Path | None = None


class PlayError(Exception):
    """A checkout could not be prepared or explored; the message says why (for the report)."""


@dataclass(frozen=True)
class LineReach:
    """For the commit found: its changed lines, those that got a mark, those the replay passed."""

    changed: int
    marked: int
    passed: int


# A scenario failure as the oracle compares it: watcher, name, scene.
Failure = tuple[str, str, str | None]


@dataclass(frozen=True)
class Oracle:
    """What "the failure shows here" means: the explore's repro, or one of the game's scenarios."""

    kind: Literal["explore", "scenario"]
    repro: Path | None = None
    scenario: str | None = None
    signature: Failure | None = None  # the scenario's failure at the tip


class Player(Protocol):
    """The game side of a bisection: every call is for one checkout of the chain."""

    def prepare(self, folder: Path) -> None: ...

    def known(self, folder: Path) -> frozenset[tuple[int, Signature]]:
        """Explore the base, every run: (run index, finding) pairs that do not count (G7)."""
        ...

    def explore(self, folder: Path, known: frozenset[tuple[int, Signature]]) -> Path | None:
        """Explore and shrink the first failure the base did not show in the same run;
        the repro file, or None if nothing else failed."""
        ...

    def scenarios(self, folder: Path) -> tuple[str, ...]:
        """The game's scenarios (nightplay/scenarios), in the order of their file names."""
        ...

    def verify(self, folder: Path, scenario: str) -> Failure | None:
        """Run one scenario once: its failure, or None if it passed. A time limit or the
        environment failing counts as None (not the game's failure)."""
        ...

    def reproduces(self, folder: Path, oracle: Oracle) -> bool | None:
        """Does the oracle's failure show here? None: this version could not be played."""
        ...

    def lines(self, folder: Path, oracle: Oracle, changes: Sequence[FileChange]) -> LineReach: ...


def execute_bisect_chain(
    options: ChainOptions, *, echo: Callable[[str], None], environ: Mapping[str, str]
) -> int:
    pool = branches(options.harmless, HARMLESS_PREFIX)
    try:
        order = pick_chain(pool, options.bug, seed=options.seed, meaning=MEANING)
    except ChainError as error:
        echo(t(Msg.BISECT_CHAIN_FAILED, detail=str(error)))
        return ExitCode.DEFINITION
    place = (options.work or default_place(options.repository, environ)).resolve() / FOLDER
    sources = [
        ChainSource(ref, options.repository if ref == options.bug else options.harmless, ref)
        for ref in order
    ]
    project = (options.project or options.repository).resolve()
    glue = project / GLUE
    name = short(options.bug)
    try:
        commits = GitChain(options.repository, place / "repo").build(options.base, sources, name)
    except WorkspaceError as error:
        echo(t(Msg.BISECT_CHAIN_FAILED, detail=str(error)))
        return ExitCode.ENVIRONMENT
    chain = {
        "base": options.base,
        "bug": options.bug,
        "seed": options.seed,
        "branch": f"{BRANCH_PREFIX}{name}",
        "clone": str(place / "repo"),
        "commits": list(commits),
        "order": list(order),
        "settings": str(glue) if glue.is_dir() else None,
        "inside": project.relative_to(options.repository.resolve()).as_posix(),
    }
    target = place / name / CHAIN_FILE
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(chain, ensure_ascii=False, indent=1), encoding="utf-8")
    at = order.index(options.bug) + 1
    echo(t(Msg.BISECT_CHAIN_DONE, count=len(order), at=at, path=str(target)))
    return ExitCode.OK
