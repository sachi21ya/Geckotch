"""The two steps ``nightplay eval`` takes for one branch (G7, ADR-0020; R0, ADR-0021).

First the branch is staged: a checked-out copy, its import cache, the explore
checkpoints made with its own code, and verify. Then it is explored. Staging does not
depend on any other branch, so every branch can be staged at the same time; exploring a
bug branch needs what the base showed, so it waits for the base. A checkpoint that a
bug branch cannot make falls back to the base's copy, so that one step waits until the
base has made its checkpoints.
"""

from __future__ import annotations

import dataclasses
import shutil
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

from apps.cli.checkpoint import CheckpointOptions, checkpoint_paths, run_checkpoint
from apps.cli.explore import ExploreOptions, ExploreRun, run_explore
from apps.cli.godot_project import RUNS_FOLDER, GodotProject, ProjectError, load_godot_project
from apps.cli.run import ExitCode
from apps.cli.verify import GameFactory, VerifyOptions, VerifyRun, run_verify
from core.evaluation import Detection, Method
from core.explore import Signature
from core.i18n import Msg, t
from core.model import Workspace
from core.ports import ClockPort, RunEnvironmentError, WorkspaceError, WorkspacePort
from core.schema import DefinitionError
from core.schema.eval_set import EvalSet

NO_RESPONSE = "no_response"  # the stall watcher's name for a game that did not answer
CHECKPOINT_ATTEMPTS = 2  # like a verify retry: one more try before it counts

# Brings a fresh checkout to where the game can start (import cache, imported files).
type Preparer = Callable[[Workspace, GodotProject, Path], None]


class UnmeasurableError(Exception):
    pass


@dataclass
class Known:
    """What the base showed, which the bug branches do not count again."""

    scenarios: set[str] = field(default_factory=set)
    runs: frozenset[tuple[int, Signature]] = frozenset()  # (run index, finding)
    counts: dict[Signature, int] = field(default_factory=dict)  # runs per finding


@dataclass(frozen=True)
class Context:
    plan: EvalSet
    runs: int
    parallel: int | None
    spaces: WorkspacePort
    prepare: Preparer
    factory: GameFactory | None
    clock: ClockPort
    environ: Mapping[str, str]
    log: Callable[[str], None]
    jobs: int = 1  # branches measured at the same time


@dataclass(frozen=True)
class Staged:
    ref: str
    workspace: Workspace
    project: GodotProject
    setup: list[Detection]  # the bug showed while making a checkpoint
    verify: VerifyRun
    notes: list[str]
    duration_s: float


@dataclass(frozen=True)
class Measured:
    staged: Staged
    seed: int
    explore: ExploreRun
    duration_s: float  # staging and exploring; not the time spent waiting for the base


class BaseCheckpoints:
    """Set once the base has made its checkpoints, or could not."""

    def __init__(self) -> None:
        self._done = threading.Event()
        self._workspace: Workspace | None = None

    def ready(self, workspace: Workspace) -> None:
        self._workspace = workspace
        self._done.set()

    def failed(self) -> None:
        self._done.set()

    def wait(self) -> Workspace:
        self._done.wait()
        if self._workspace is None:
            raise UnmeasurableError(t(Msg.EVAL_NOTE_PREPARE_FAILED, detail="base"))
        return self._workspace


def stage_branch(context: Context, ref: str, base: BaseCheckpoints, *, is_base: bool) -> Staged:
    """Check out ``ref``, prepare it, make its checkpoints and run verify."""
    context = _for_ref(context, ref)
    clock = context.clock
    t0 = clock.monotonic()
    context.log(f"== {ref}")
    try:
        try:
            workspace = context.spaces.prepare(ref.replace("/", "-"), ref)
            project = load_godot_project(workspace.path, context.environ)
            context.prepare(workspace, project, project.glue / RUNS_FOLDER)
        except (WorkspaceError, ProjectError, DefinitionError, RunEnvironmentError) as error:
            raise UnmeasurableError(str(error)) from error
        notes, setup = _checkpoints(context, workspace, project, None if is_base else base)
    except BaseException:
        if is_base:
            base.failed()
        raise
    if is_base:
        base.ready(workspace)
    verify = run_verify(
        VerifyOptions(workspace.path),
        echo=context.log,
        factory=context.factory,
        clock=clock,
        environ=context.environ,
    )
    return Staged(ref, workspace, project, setup, verify, notes, clock.monotonic() - t0)


def explore_branch(context: Context, staged: Staged, known: Known, *, is_base: bool) -> Measured:
    """Explore a staged branch; the base runs every planned run and shrinks nothing."""
    context = _for_ref(context, staged.ref)
    clock = context.clock
    t0 = clock.monotonic()
    parallel = context.parallel
    explore_settings = staged.project.settings.explore
    if is_base and context.jobs > 1:
        # Every bug branch waits for the base's explore, so it gets their share too.
        parallel = (parallel or explore_settings.parallel) * context.jobs
    run = run_explore(
        ExploreOptions(
            staged.workspace.path,
            runs=context.runs,
            seed=context.plan.seed,
            parallel=parallel,
            keep_going=is_base,
            known=known.runs,
            shrink=not is_base and context.plan.shrink,
        ),
        echo=context.log,
        factory=context.factory,
        clock=clock,
        environ=context.environ,
    )
    codes = (staged.verify.code, run.code)
    if is_base and (ExitCode.DEFINITION in codes or ExitCode.ENVIRONMENT in codes):
        detail = f"verify {staged.verify.code} / explore {run.code}"
        raise UnmeasurableError(t(Msg.EVAL_NOTE_PREPARE_FAILED, detail=detail))
    plan_seed = context.plan.seed
    seed = plan_seed if plan_seed is not None else staged.project.settings.seed
    return Measured(staged, seed, run, staged.duration_s + clock.monotonic() - t0)


def _for_ref(context: Context, ref: str) -> Context:
    """With branches measured at once, their log lines mix: each starts with its branch."""
    if context.jobs == 1:
        return context
    log = context.log
    return dataclasses.replace(context, log=lambda line: log(f"[{ref}] {line}"))


def _checkpoints(
    context: Context, workspace: Workspace, project: GodotProject, base: BaseCheckpoints | None
) -> tuple[list[str], list[Detection]]:
    """Make the explore checkpoints with this checkout's code; fall back to the base's.

    A failure is tried once more, like a verify retry. Failing twice with the same
    watcher finding is the branch's bug showing on the way (a detection); anything
    else is a note.
    """
    notes: list[str] = []
    detections: list[Detection] = []
    for checkpoint in context.plan.checkpoints:
        options = CheckpointOptions(
            workspace.path,
            checkpoint.name,
            at=checkpoint.at,
            scenario=checkpoint.scenario,
            step=checkpoint.step,
        )
        runs = []
        for _ in range(CHECKPOINT_ATTEMPTS):
            run = run_checkpoint(
                options,
                echo=context.log,
                factory=context.factory,
                clock=context.clock,
                environ=context.environ,
            )
            runs.append(run)
            if run.code == ExitCode.OK:
                break
        first = runs[0]
        if runs[-1].code == ExitCode.OK:
            if len(runs) > 1:
                detail = first.problem or "-"
                notes.append(t(Msg.EVAL_NOTE_CHECKPOINT_FLAKY, name=checkpoint.name, detail=detail))
            continue
        detail = runs[-1].problem or "-"
        if base is None:
            raise UnmeasurableError(
                t(Msg.EVAL_NOTE_CHECKPOINT_COPIED, name=checkpoint.name, detail=detail)
            )
        signatures = {Signature.of(run.finding) if run.finding else None for run in runs}
        finding = runs[-1].finding
        # "The game did not answer in time" is a wall-clock limit: a busy machine trips it
        # as well as a hung game, so a setup that stops on it is a note, not a find.
        reported = finding is not None and finding.name != NO_RESPONSE
        if finding is not None and reported and len(signatures) == 1:
            detections.append(
                Detection(
                    method=Method.SETUP,
                    watcher=finding.watcher.value,
                    name=finding.name,
                    scene=finding.scene,
                    scenario=checkpoint.name,
                )
            )
        base_project = load_godot_project(base.wait().path, context.environ)
        for source, target in zip(
            checkpoint_paths(base_project, checkpoint.name),
            checkpoint_paths(project, checkpoint.name),
            strict=True,
        ):
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
        notes.append(t(Msg.EVAL_NOTE_CHECKPOINT_COPIED, name=checkpoint.name, detail=detail))
    return notes, detections
