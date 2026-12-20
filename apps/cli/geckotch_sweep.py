"""``nightplay geckotch sweep``: every scene of two commits opened on its own (PM 11/27,
ADR-0095).

The cheapest way to reach more of any game without playing it. The two commits go to a
private clone (as ``observe-quick`` does, ADR-0066); np_sweep.gd and np_observe.gd go into
each one's ``nightplay/sweep/``; each is imported. Each scene (the .tscn files, not an
add-on's: core/observe/sweep.py) is put in the tree, run some frames (fixed), and its tree,
the kinds of the errors it gave, whether it opened and whether it ended the game are kept
(a scene that ends the game: the scenes after it go on in a new Godot). A game that
builds its scenes in code has few of them (a trial game: one, PM 11/27): a node is also made of
each of its scripts that is a node and needs no argument, and run the same way. The base
runs 3 times, the head twice; they are judged as observe runs are (``observe_result``),
each scene's or script's part on its own, a new kind of error the only error that counts.
The report says how many scenes and scripts each side has, how many were not opened or
made and why, and how many ended the game.
"""

from __future__ import annotations

import json
import os
import shutil
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from adapters.device_godot import import_resources
from adapters.device_godot.sweep import FOLDER as IN_GAME
from adapters.device_godot.sweep import GodotSweep
from adapters.vcs_git import GitWorktrees, PrivateClone
from apps.cli.godot_project import ProjectError, load_godot_project
from apps.cli.observe import ObserveOptions, observe_result, read_run
from apps.cli.observe_quick import Importer, render
from apps.cli.run import ExitCode
from apps.cli.twin_quick import default_place
from core.i18n import Msg, t
from core.observe.sweep import (
    SweepPart,
    remaining_after,
    run_text,
    scenes_of,
    scripts_of,
    tally,
)
from core.ports import ClockPort, SweepPort, WorkspaceError
from core.schema import DefinitionError

HELPERS = Path(__file__).resolve().parents[2] / "godot_addon" / "observe"
SCRIPTS = ("np_sweep.gd", "np_observe.gd")
SOUNDS = HELPERS.parent / "addons" / "nightplay" / "sounds.gd"  # np_sounds.gd (ADR-0096)
FOLDER = "sweep"
BASE_BRANCH = "nightplay-sweep-base"
HEAD_BRANCH = "nightplay-sweep-head"
BASE_RUNS = 3  # values that differ between these are left out (ADR-0059)
HEAD_RUNS = 2  # changed only when both runs show it (ADR-0060)
SIDES = {BASE_BRANCH: "base", HEAD_BRANCH: "head"}


@dataclass(frozen=True)
class SweepOptions:
    project: Path  # the folder with nightplay/nightplay.yaml
    base: str = "HEAD~1"
    head: str = "HEAD"
    frames: int = 30  # 0.5 s a scene or script: 3 + 2 runs in 10 minutes (PM 11/27)
    work: Path | None = None


def execute_sweep(
    options: SweepOptions,
    *,
    echo: Callable[[str], None],
    environ: Mapping[str, str] = os.environ,
    sweep: Callable[[Path], SweepPort] | None = None,
    importer: Importer | None = None,
    clock: ClockPort | None = None,
    render_game: bool = False,
    desktop: str = "",
) -> int:
    from adapters.clock_system import SystemClock

    clock = clock or SystemClock()
    started = clock.monotonic()
    try:
        project = load_godot_project(options.project.resolve(), environ)
    except (ProjectError, DefinitionError) as error:
        echo(str(error))
        return ExitCode.DEFINITION
    try:
        top = PrivateClone.toplevel(project.game)
    except WorkspaceError:
        echo(t(Msg.TWIN_QUICK_NOT_GIT, path=str(project.game)))
        return ExitCode.DEFINITION
    place = (options.work or default_place(top, environ)).resolve() / FOLDER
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
    inside = project.game.resolve().relative_to(top)
    worktrees = GitWorktrees(clone.place, place / "worktrees")
    port = (sweep or (lambda executable: GodotSweep(executable, environ, clock,
                                                    render=render_game, desktop=desktop)))(
        project.executable
    )  # fmt: skip
    load = importer or import_resources
    runs = place / "runs"
    shutil.rmtree(runs, ignore_errors=True)
    runs.mkdir(parents=True)
    logs: dict[str, list[Path]] = {}
    scenes: dict[str, list[str]] = {}  # the scenes, then the scripts
    scripts: dict[str, list[str]] = {}
    for name, ref, count in (
        (BASE_BRANCH, options.base, BASE_RUNS),
        (HEAD_BRANCH, options.head, HEAD_RUNS),
    ):
        folder = worktrees.prepare(name, name).path / inside
        put_helpers(folder)
        files = [p.relative_to(folder).as_posix() for p in folder.rglob("*.*")]
        scripts[name] = scripts_of(files)
        scenes[name] = scenes_of(files) + scripts[name]
        if not scenes[name]:
            echo(t(Msg.SWEEP_NO_SCENES, ref=ref))
            return ExitCode.DEFINITION
        echo(t(Msg.OBSERVE_QUICK_IMPORT, ref=ref))
        load(project.executable, folder, runs / f"import-{name}.log", user_dir=runs / "import")
        logs[name] = []
        for index in range(1, count + 1):
            echo(t(Msg.SWEEP_RUN, ref=ref, index=index, count=count, scenes=len(scenes[name])))
            parts = sweep_once(port, folder, scenes[name], runs / f"{name}-{index}",
                               frames=options.frames)  # fmt: skip
            log = runs / f"{name}-{index}.log"
            log.write_text(run_text(parts, scenes[name]) + "NP_EXIT 0\n", encoding="utf-8")
            logs[name].append(log)
    result = observe_result(
        ObserveOptions(
            tuple(logs[BASE_BRANCH]),
            tuple(logs[HEAD_BRANCH]),
            repo=clone.place,
            base_ref=BASE_BRANCH,
            branch_ref=HEAD_BRANCH,
            sweep=True,
        )
    )
    counts = {name: tally(read_run(paths[0]).values) for name, paths in logs.items()}
    result["scenes"] = {SIDES[n]: len(found) - len(scripts[n]) for n, found in scenes.items()}
    result["scripts"] = {SIDES[name]: len(found) for name, found in scripts.items()}
    result["not_opened"] = {SIDES[name]: count.not_opened for name, count in counts.items()}
    result["why"] = {SIDES[name]: count.why for name, count in counts.items()}
    result["crashed"] = {SIDES[name]: count.crashed for name, count in counts.items()}
    result["seconds"] = round(clock.monotonic() - started, 1)
    result["commits"] = {SIDES[name]: commit for name, commit in commits.items()}
    table = place / "results" / f"{datetime.now():%Y%m%d-%H%M%S}.md"
    table.parent.mkdir(parents=True, exist_ok=True)
    text = render(result, options.base, options.head) + _counts(result) + "\n"
    table.write_text(text, encoding="utf-8", newline="\n")
    table.with_suffix(".json").write_text(json.dumps(result, ensure_ascii=False, indent=1),
                                          encoding="utf-8")  # fmt: skip
    echo(text)
    echo(t(Msg.EVAL_SAVED, path=str(table)))
    return ExitCode.OK


def sweep_once(port: SweepPort, folder: Path, scenes: Sequence[str], logs: Path, *,
               frames: int) -> list[SweepPart]:  # fmt: skip
    """One sweep of every scene: a new Godot after each scene that ended the game."""
    parts: list[SweepPart] = []
    remaining = list(scenes)
    while remaining:
        part = port.run(folder, remaining, logs / f"part-{len(parts) + 1}.log", frames=frames)
        parts.append(part)
        remaining = remaining_after(part.text, remaining)
    return parts


def put_helpers(folder: Path) -> None:
    """The sweep's scripts in the game's nightplay/sweep/ (the real tests make theirs so too)."""
    target = folder / IN_GAME
    shutil.rmtree(target, ignore_errors=True)
    target.mkdir(parents=True)
    for name in SCRIPTS:
        shutil.copyfile(HELPERS / name, target / name)
    shutil.copyfile(SOUNDS, target / "np_sounds.gd")


def _counts(result: Mapping[str, object]) -> str:
    def side(key: str, which: str) -> object:
        value = result[key]
        assert isinstance(value, dict)
        return value[which]

    return "- " + t(
        Msg.SWEEP_COUNTS,
        base=side("scenes", "base"),
        head=side("scenes", "head"),
        base_scripts=side("scripts", "base"),
        head_scripts=side("scripts", "head"),
        why=", ".join(f"{k} {v}" for k, v in _why(result).items()) or "-",
        base_not_opened=side("not_opened", "base"),
        head_not_opened=side("not_opened", "head"),
        base_crashed=side("crashed", "base"),
        head_crashed=side("crashed", "head"),
        seconds=result["seconds"],
    )


def _why(result: Mapping[str, object]) -> dict[str, int]:
    """Why the head's scenes and scripts were not opened or made, and how many."""
    why = result["why"]
    assert isinstance(why, dict)
    head = why["head"]
    assert isinstance(head, dict)
    return head
