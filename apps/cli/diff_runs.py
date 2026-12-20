"""D's tests run on one version (ADR-0142), as ``observe-run`` ran them for the measured sets
(loop-harness f63161a, apps/cli/observe_run.py).

``git archive`` of the commit into a tree, NightPlay's own files taken out, Godot's import once
(once more when it fails, ADR-0041), the tests put in ``ai_tests/`` beside project.godot, the
whole tree (``.godot/`` with it) copied once per run, and the runs started together, each in its
own tree with its own user:// folder, each stopped at 360 s (funnel-v6's limit). Copies and
removals take Windows' long form of the paths: Godot's import names files after the game's own,
past 260 characters (ADR-0143). Every run's
output goes to ``<logs>/<name>-<i>.log``, ending ``NP_EXIT <code>``, the shape observe-judge
reads. The trees are the caller's to delete."""

from __future__ import annotations

import os
import shutil
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from apps.cli.engine_layout import layout_of
from apps.cli.write import TAKEN_OUT, export_said
from core.ports_loop import ImportInRunPort, VersionError, VersionPort

BEFORE_RUNS = 2  # h2-judge.sh: NP_BASE_RUNS=2
RUN_LIMIT_S = 360.0  # funnel-v6's TIME_LIMIT_S: the writer is told 2 minutes
IMPORT_LIMIT_S = 300.0
IMPORT_TRIES = 2


def long_path(path: Path) -> str:
    """The path in Windows' long form (``\\\\?\\``), which file calls take past 260 characters
    when LongPathsEnabled is 0, Windows' default (ADR-0143); as it is elsewhere."""
    full = str(path.resolve())
    if os.name != "nt" or full.startswith("\\\\?\\"):
        return full
    if full.startswith("\\\\"):  # \\server\share
        return "\\\\?\\UNC\\" + full[2:]
    return "\\\\?\\" + full


@dataclass(frozen=True)
class Version:
    repo: Path
    commit: str
    project_dir: str  # the project's folder in the tree ("." at the top)
    name: str  # before, after: the logs' names
    tests: Path  # the gated ai_tests folder
    work: Path  # this version's trees
    logs: Path
    engine: str = "godot"  # whose layout the tests take (ADR-0161 addendum 1)


def prepare(
    version: Version, versions: VersionPort, echo: Callable[[str], None] = lambda _line: None
) -> tuple[Path, bool]:
    """The version's tree, imported, with the tests in, git's warnings said; and whether its git
    LFS files are their pointers (ADR-0160). Raises VersionError."""
    shutil.rmtree(long_path(version.work), ignore_errors=True)
    tree = version.work / "tree"
    exported = versions.export(version.repo, version.commit, tree)
    for line in export_said(exported):
        echo(line)
    game = tree / version.project_dir
    for name in TAKEN_OUT:
        shutil.rmtree(long_path(tree / name), ignore_errors=True)
        shutil.rmtree(long_path(game / name), ignore_errors=True)
    log = version.logs / f"{version.name}.import.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    code: int | None = None
    if version.engine == "unity" and isinstance(versions, ImportInRunPort):
        # each run's -runTests imports (ADR-0161 addendum 6); the Library comes from a tree
        # D is done with: the writer's after its gate, or a run's (addendum 8)
        versions.prime(game, move=True)
        code = 0
    for _try in range(IMPORT_TRIES if code != 0 else 0):
        code = versions.import_once(game, log, version.work / "import-appdata", IMPORT_LIMIT_S)
        if code == 0:
            break
    if code != 0:
        said = "godot --import" if version.engine != "unity" else "Unity -batchmode -quit"
        raise VersionError(f"{said} ({version.name}): {code} ({log})")
    tests = game / layout_of(version.engine).tests
    shutil.rmtree(long_path(tests), ignore_errors=True)
    shutil.copytree(long_path(version.tests), long_path(tests))
    return tree, exported.pointers


def run_in_place(
    version: Version, tree: Path, indexes: Sequence[int], versions: VersionPort
) -> list[Path]:
    """Runs ``indexes`` of the version one after the other in ``tree`` itself, with the Library
    its last run, or its import, compiled: runs of one commit need not compile again (Unity,
    ADR-0161 addendum 21). The adapter clears what a run left outside the tree."""
    game = tree / version.project_dir
    script = layout_of(version.engine).script
    logs = []
    for index in indexes:
        log = version.logs / f"{version.name}-{index}.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        versions.run(game, script, log, version.work / f"appdata-{index}", RUN_LIMIT_S)
        logs.append(log)
    return logs


def run(
    version: Version,
    tree: Path,
    indexes: Sequence[int],
    versions: VersionPort,
    *,
    last: bool = False,
) -> list[Path]:
    """Runs ``indexes`` of the version at once, each in a copy of ``tree``: their logs.
    ``last``: no run of the version comes after, so on Unity the last index takes ``tree``
    itself, moved, and is not copied (a Library is GBs on a large game: ADR-0161 addendum 8)."""
    for i, index in enumerate(indexes):
        dest = long_path(version.work / f"tree-{index}")
        if last and version.engine == "unity" and i == len(indexes) - 1:
            Path(long_path(tree)).rename(dest)
        else:
            shutil.copytree(long_path(tree), dest)

    def one(index: int) -> Path:
        game = version.work / f"tree-{index}" / version.project_dir
        log = version.logs / f"{version.name}-{index}.log"
        script = layout_of(version.engine).script
        versions.run(game, script, log, version.work / f"appdata-{index}", RUN_LIMIT_S)
        return log

    with ThreadPoolExecutor(max_workers=max(1, len(indexes))) as pool:
        return list(pool.map(one, indexes))
