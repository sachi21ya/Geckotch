"""``nightplay twin --base <ref>``: two commits of the person's game, with no set file (ADR-0050).

A first report must not need a set file, branches made for NightPlay, or NightPlay's
settings committed into both versions (onboarding step 1: both games got stuck on
exactly these). This writes the set itself, into a work folder of NightPlay's own:

- the two commits become branches of a private clone (adapters/vcs_git/clone.py), so
  the game's repository gets no worktree and no branch;
- each checkout gets the settings of the working folder (``nightplay/`` beside
  project.godot, without its runs), so both versions are played the same way even when
  the settings were never committed.
"""

from __future__ import annotations

import hashlib
import shutil
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Protocol

from adapters.vcs_git import GitWorktrees, PrivateClone
from apps.cli.godot_project import find_game
from apps.cli.run import ExitCode
from apps.cli.setup_note import no_setup
from apps.cli.twin import TwinOptions, execute_twin
from core.i18n import Msg, t
from core.model import Workspace
from core.ports import ChangesPort, WorkspaceError, WorkspacePort

GLUE = "nightplay"
CONFIG = "nightplay.yaml"
LEFT_BEHIND = ("runs", "repro")  # what earlier runs wrote: not settings
BASE_BRANCH = "nightplay-base"
HEAD_BRANCH = "nightplay-head"
DEFAULT_RUNS = 12


@dataclass(frozen=True)
class QuickOptions:
    project: Path  # the folder of project.godot, in the person's working copy
    base: str  # the version to compare with: any git ref of the game
    head: str = "HEAD"
    work: Path | None = None  # NightPlay's work folder; default_place() when None
    runs: int = DEFAULT_RUNS
    parallel: int | None = None
    tests: bool = True
    check: bool = True
    explain: bool = True
    confirm: bool = True
    reruns: int = 0  # the suspect findings' runs N times more (ADR-0119)
    geckotch: bool = True  # the Geckotch words in the table: "changed", not "bug" (ADR-0065)


class TwinRunner(Protocol):
    def __call__(
        self,
        options: TwinOptions,
        *,
        echo: Callable[[str], None],
        workspaces: WorkspacePort,
        changes: ChangesPort,
    ) -> int: ...


def execute_quick(
    options: QuickOptions,
    *,
    echo: Callable[[str], None],
    environ: Mapping[str, str],
    run_twin: TwinRunner | None = None,
) -> int:
    project = find_game(options.project) or options.project.resolve()  # one rule (PM 11/27)
    glue = project / GLUE
    if not (glue / CONFIG).is_file():
        echo(no_setup(project))
        return ExitCode.DEFINITION
    try:
        top = PrivateClone.toplevel(project)
    except WorkspaceError:
        echo(t(Msg.TWIN_QUICK_NOT_GIT, path=str(project)))
        return ExitCode.DEFINITION
    place = (options.work or default_place(top, environ)).resolve()
    clone = PrivateClone(top, place / "repo")
    commits: dict[str, str] = {}
    for name, ref in ((BASE_BRANCH, options.base), (HEAD_BRANCH, options.head)):
        try:
            commits[name] = clone.resolve(ref)
        except WorkspaceError:
            echo(t(Msg.TWIN_QUICK_BAD_REF, ref=ref, path=str(top)))
            return ExitCode.DEFINITION
    try:
        for name, commit in commits.items():
            clone.pin(name, commit)
    except WorkspaceError as error:
        echo(t(Msg.EVAL_BASE_FAILED, detail=str(error)))
        return ExitCode.ENVIRONMENT
    set_file = place / "set.yaml"
    set_file.write_text(_set_text(clone.place, place / "worktrees"), encoding="utf-8")
    echo(t(Msg.TWIN_QUICK_WORK, base=options.base, head=options.head, path=str(place)))
    worktrees = GitWorktrees(clone.place, place / "worktrees", owned=True)
    spaces = WithSettings(worktrees, glue, project.relative_to(top))
    runner = run_twin or _run
    return runner(
        TwinOptions(
            set_file,
            runs=options.runs,
            parallel=options.parallel,
            tests=options.tests,
            check=options.check,
            explain=options.explain,
            confirm=options.confirm,
            reruns=options.reruns,
            geckotch=options.geckotch,
        ),
        echo=echo,
        workspaces=spaces,
        changes=worktrees,
    )


def default_place(repository: Path, environ: Mapping[str, str]) -> Path:
    """A folder of NightPlay's own for this repository, outside the game."""
    root = environ.get("LOCALAPPDATA")
    base = Path(root) / "NightPlay" if root else Path.home() / ".cache" / "nightplay"
    tag = hashlib.sha1(str(repository.resolve()).encode("utf-8")).hexdigest()[:8]
    return base / "twin" / f"{repository.name}-{tag}"


class WithSettings:
    """Checkouts that get the working folder's NightPlay settings on top."""

    def __init__(self, inner: WorkspacePort, glue: Path, project: Path) -> None:
        self._inner = inner
        self._glue = glue
        self._project = project  # the folder of project.godot, inside the repository

    def prepare(self, name: str, ref: str) -> Workspace:
        space = self._inner.prepare(name, ref)
        folder = space.path / self._project
        shutil.copytree(
            self._glue,
            folder / GLUE,
            dirs_exist_ok=True,
            ignore=shutil.ignore_patterns(*LEFT_BEHIND),
        )
        # The game's folder, not the repository's top: whatever runs on the workspace
        # reads nightplay/ beside it (a game whose project.godot is in game/, as atobarai's).
        return replace(space, path=folder)


def _set_text(repository: Path, worktrees: Path) -> str:
    return (
        "# Written by nightplay twin --base: the two versions, as branches of NightPlay's clone.\n"
        "schema: nightplay/eval-set@1\n"
        f"repository: {repository.as_posix()}\n"
        f"worktrees: {worktrees.as_posix()}\n"
        f"base: {BASE_BRANCH}\n"
        f"runs: {DEFAULT_RUNS}\n"
        "shrink: false\n"
        f"branches: [{HEAD_BRANCH}]\n"
    )


def _run(
    options: TwinOptions,
    *,
    echo: Callable[[str], None],
    workspaces: WorkspacePort,
    changes: ChangesPort,
) -> int:
    return execute_twin(options, echo=echo, workspaces=workspaces, changes=changes)
