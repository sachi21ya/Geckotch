"""One observed pass of ``nightplay twin`` over a checked-out version (ADR-0022).

A pass makes the checkpoints explore starts from, plays the scenarios written from the
base (ADR-0058), plays the explore runs, then runs the game's own tests; every game it
starts carries the observer. What it keeps is one trace per run, under a name that is
the same in every version: ``scenario/<id>``, ``explore/<index>``,
``test/<script>::<test>``. The run that makes a checkpoint is not kept (ADR-0036); what
a watcher finds in it goes under ``setup/<checkpoint>``.
"""

from __future__ import annotations

import shutil
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path

from adapters.device_godot import GodotConfig, GodotGame
from adapters.device_godot.twin import observed, read_hits, trace_file
from apps.cli.checkpoint import CheckpointOptions, checkpoint_paths, run_checkpoint
from apps.cli.explore import ExploreOptions, boot_findings, plan_explore, run_explore
from apps.cli.godot_project import RUNS_FOLDER, GodotProject, ProjectError, load_godot_project
from apps.cli.run import ExitCode, new_run_folder, result_label
from apps.cli.verify import GameFactory, VerifyOptions, run_verify
from core.explore import Signature
from core.i18n import Msg, t
from core.model import Workspace
from core.ports import (
    ClockPort,
    GameTestsPort,
    RunEnvironmentError,
    SteppedGamePort,
    WorkspaceError,
    WorkspacePort,
)
from core.runner import TestReport
from core.scenario import Finding, describe
from core.schema import DefinitionError
from core.schema.eval_set import EvalSet
from core.twin import Trace, Unit, parse_trace
from core.verifier import Status

CHECKPOINT_ATTEMPTS = 2  # as nightplay eval: one more try before giving up
FAILED_TEST = "fail"
SCENARIO, EXPLORE, TEST = "scenario/", "explore/", "test/"
# The kind of a scenario that failed without a watcher (a definition, the environment):
# only a note, as a failed test of the game is.
SCENARIO_KIND = "scenario"

# Brings a fresh checkout to where the game can start (import cache, imported files).
type Preparer = Callable[[Workspace, GodotProject, Path], None]


class UnmeasurableError(Exception):
    """A version could not be checked out or brought to where its game starts."""


def checkout(
    spaces: WorkspacePort, prepare: Preparer, ref: str, environ: Mapping[str, str], name: str = ""
) -> tuple[Workspace, GodotProject]:
    """Check ``ref`` out in the folder ``name`` (the ref's own by default) and prepare it."""
    try:
        workspace = spaces.prepare(name or ref.replace("/", "-"), ref)
        project = load_godot_project(workspace.path, environ)
        prepare(workspace, project, project.glue / RUNS_FOLDER)
    except (WorkspaceError, ProjectError, DefinitionError, RunEnvironmentError) as error:
        raise UnmeasurableError(str(error)) from error
    return workspace, project


@dataclass(frozen=True)
class PassContext:
    plan: EvalSet
    runs: int
    parallel: int | None
    clock: ClockPort
    environ: Mapping[str, str]
    log: Callable[[str], None]
    factory: GameFactory | None = None
    tests: GameTestsPort | None = None  # None: the game's own tests are not run
    # A version that cannot make a checkpoint with its own code uses the base's.
    base_project: GodotProject | None = None
    # False for a later pass over the same checkout: its checkpoints are already there,
    # and two passes at once must not write the same files.
    checkpoints: bool = True
    # Only these runs (None: every run). The checkpoints are made whenever an explore
    # run, which starts from one, is wanted.
    only: frozenset[str] | None = None
    # What the base shows as it boots: passed over in every explore run (ADR-0043).
    boot_known: frozenset[Signature] = frozenset()
    # The folder of scenarios written from the base, played in every version (ADR-0058).
    scenarios: Path | None = None

    def wants(self, prefix: str) -> bool:
        return self.only is None or any(run.startswith(prefix) for run in self.only)


@dataclass
class Pass:
    units: dict[str, Unit] = field(default_factory=dict)
    # run -> (the watcher's kind, what it showed)
    watchers: dict[str, tuple[str, str]] = field(default_factory=dict)
    failed_tests: tuple[str, ...] = ()
    notes: list[str] = field(default_factory=list)
    # run -> the marks it passed, None when it printed none (a replay, ADR-0056)
    hits: dict[str, frozenset[str] | None] = field(default_factory=dict)


class Recorder:
    """A game factory that starts every game with the observer and remembers its folder."""

    def __init__(self, inner: GameFactory | None) -> None:
        self._inner: GameFactory = inner or (lambda config, clock: GodotGame(config, clock))
        self._dirs: list[Path] = []

    def __call__(self, config: GodotConfig, clock: ClockPort) -> SteppedGamePort:
        self._dirs.append(config.log_dir)  # trials run in threads; append is atomic
        return self._inner(observed(config), clock)

    def take(self) -> list[Path]:
        """The evidence folders of the games started since the last call."""
        taken, self._dirs = self._dirs, []
        return taken


def boot_known(context: PassContext, project: GodotProject) -> tuple[Finding, ...]:
    """What the base shows as it boots, untouched, with the observer on as in every run."""
    return boot_findings(project, factory=Recorder(context.factory), clock=context.clock)


def read_trace(log_dir: Path) -> Trace:
    path = trace_file(log_dir)
    if not path.is_file():
        return Trace()
    return parse_trace(path.read_text(encoding="utf-8", errors="replace"))


def observe(context: PassContext, project: GodotProject, workspace: Path) -> Pass:
    done = Pass()
    recorder = Recorder(context.factory)
    if context.checkpoints and context.wants(EXPLORE):
        _checkpoints(context, project, workspace, recorder, done)
    if context.scenarios is not None and context.wants(SCENARIO):
        _scenarios(context, context.scenarios, workspace, recorder, done)
    if context.wants(EXPLORE):
        _explore(context, workspace, recorder, done)
    tests = context.tests if context.wants(TEST) else None
    if tests is not None and tests.available(project.game):
        _tests(context, project, tests, done)
    if context.only is not None:
        done.units = {run: unit for run, unit in done.units.items() if run in context.only}
    return done


# --- the steps ----------------------------------------------------------------------------


def _checkpoints(
    context: PassContext, project: GodotProject, workspace: Path, recorder: Recorder, done: Pass
) -> None:
    for checkpoint in context.plan.checkpoints:
        options = CheckpointOptions(
            workspace,
            checkpoint.name,
            at=checkpoint.at,
            scenario=checkpoint.scenario,
            step=checkpoint.step,
        )
        run = None
        for _ in range(CHECKPOINT_ATTEMPTS):
            run = run_checkpoint(
                options,
                echo=context.log,
                factory=recorder,
                clock=context.clock,
                environ=context.environ,
            )
            if run.code == ExitCode.OK:
                break
        run_id = f"setup/{checkpoint.name}"
        recorder.take()  # not compared (ADR-0036)
        if run is None or run.code == ExitCode.OK:
            continue
        if run.finding is not None:
            done.watchers[run_id] = (run.finding.watcher.value, describe(run.finding))
        detail = run.problem or "-"
        if context.base_project is None:
            done.notes.append(t(Msg.TWIN_NOTE_STEP_FAILED, step=run_id, detail=detail))
            continue
        for source, target in zip(
            checkpoint_paths(context.base_project, checkpoint.name),
            checkpoint_paths(project, checkpoint.name),
            strict=True,
        ):
            if source.is_file():
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, target)
        done.notes.append(t(Msg.EVAL_NOTE_CHECKPOINT_COPIED, name=checkpoint.name, detail=detail))


def _explore(context: PassContext, workspace: Path, recorder: Recorder, done: Pass) -> None:
    options = ExploreOptions(
        workspace,
        runs=context.runs,
        seed=context.plan.seed,
        parallel=context.parallel,
        keep_going=True,  # every planned run, in every version
        shrink=False,
        ignore=context.boot_known,
        menus=True,  # a run stuck in the boot scene presses its buttons (ADR-0045)
    )
    if context.only is not None:
        # Asked for some runs only (ADR-0028): those, as they were drawn, and no others.
        planned = plan_explore(options, echo=context.log, environ=context.environ)
        if planned is not None:
            wanted = tuple(
                trial for trial in planned[0] if f"{EXPLORE}{trial.index:04d}" in context.only
            )
            options = replace(options, trials=wanted)
    run = run_explore(
        options,
        echo=context.log,
        factory=recorder,
        clock=context.clock,
        environ=context.environ,
    )
    for log_dir in recorder.take():  # <run>/t<index>-<counter>
        index = log_dir.name[1:].split("-")[0]
        done.units[f"explore/{index}"] = read_trace(log_dir)
        done.hits[f"explore/{index}"] = read_hits(log_dir)
    for result in run.found:
        finding = result.findings[0]
        done.watchers[f"explore/{result.trial.index:04d}"] = (
            finding.watcher.value,
            describe(finding),
        )
    if run.code in (ExitCode.DEFINITION, ExitCode.ENVIRONMENT):
        done.notes.append(t(Msg.TWIN_NOTE_STEP_FAILED, step="explore", detail=str(run.code)))


def _scenarios(
    context: PassContext, folder: Path, workspace: Path, recorder: Recorder, done: Pass
) -> None:
    """Each scenario once, as ``nightplay verify`` plays it, with the observer on.

    A scenario that fails is a watcher's finding of its kind: an until that never held is
    a stall, a ``do`` or a watch the game could not run is a missing thing (ADR-0058).
    """
    wanted: tuple[str, ...] = ()
    if context.only is not None:
        wanted = tuple(sorted(r[len(SCENARIO) :] for r in context.only if r.startswith(SCENARIO)))
    run = run_verify(
        VerifyOptions(workspace, scenarios=wanted, scenario_dir=folder),
        echo=context.log,
        factory=recorder,
        clock=context.clock,
        environ=context.environ,
    )
    by_scenario: dict[str, list[Path]] = {}
    for log_dir in recorder.take():  # <run>/<scenario>/r<repetition>-a<attempt>
        by_scenario.setdefault(log_dir.parent.name, []).append(log_dir)
    for scenario, dirs in by_scenario.items():
        # Of several attempts at the same scenario, the one that got furthest.
        traces = {log_dir: read_trace(log_dir) for log_dir in dirs}
        furthest = max(dirs, key=lambda log_dir: traces[log_dir].end)
        done.units[SCENARIO + scenario] = traces[furthest]
        done.hits[SCENARIO + scenario] = read_hits(furthest)
    for report in run.reports:
        if report.outcome.status is Status.FAILED:
            done.watchers[SCENARIO + report.test_id] = (_kind(report), result_label(report))
    if run.code in (ExitCode.DEFINITION, ExitCode.ENVIRONMENT):
        done.notes.append(t(Msg.TWIN_NOTE_STEP_FAILED, step="scenario", detail=str(run.code)))


def _kind(report: TestReport) -> str:
    failure = report.attempts[-1].result.failure if report.attempts else None
    watcher = failure.data.get("watcher") if failure is not None else None
    return watcher if isinstance(watcher, str) else SCENARIO_KIND


def _tests(context: PassContext, project: GodotProject, tests: GameTestsPort, done: Pass) -> None:
    out_dir = new_run_folder(project.glue / RUNS_FOLDER, context.clock) / "tests"
    scripts: set[str] | None = None
    if context.only is not None:
        names = [run[len(TEST) :] for run in context.only if run.startswith(TEST)]
        scripts = {name.split("::", 1)[0] for name in names}
    try:
        run = tests.run(project.game, out_dir, seed=project.settings.seed, scripts=scripts)
    except RunEnvironmentError as error:
        done.notes.append(t(Msg.TWIN_NOTE_STEP_FAILED, step="tests", detail=str(error)))
        return
    failed: list[str] = []
    for path in run.traces:
        if not path.is_file():
            continue
        trace = parse_trace(path.read_text(encoding="utf-8", errors="replace"))
        for name, segment in trace.segments().items():
            done.units[f"test/{name}"] = segment
            if segment.status == FAILED_TEST:
                failed.append(name)
    done.failed_tests = tuple(failed)
    done.notes += [t(Msg.TWIN_NOTE_STEP_FAILED, step="tests", detail=p) for p in run.problems]
