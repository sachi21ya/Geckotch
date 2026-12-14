"""``nightplay explore`` and ``nightplay replay`` (G5, ADR-0018).

explore: plan random runs from the configured starts, run them in parallel, and on the
first failure shrink it and write a repro file. replay: run a repro file again.
"""

from __future__ import annotations

import os
import re
import shutil
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path

from adapters.clock_system import SystemClock
from adapters.device_godot import GodotGame
from apps.cli.checkpoint import CHECKPOINTS_FOLDER, game_commit
from apps.cli.godot_project import (
    RUNS_FOLDER,
    GodotProject,
    ProjectError,
    game_config,
    load_godot_project,
)
from apps.cli.run import ExitCode, new_run_folder
from apps.cli.verify import GameFactory
from core.explore import (
    BUILT_IN_ACTIONS,
    FindingNote,
    Repro,
    ReproError,
    Shrunk,
    Signature,
    Start,
    StartChoice,
    Trial,
    TrialResult,
    dump,
    load,
    plan_trial,
    run_batch,
    run_trial,
    shrink,
)
from core.i18n import Msg, t
from core.ports import ClockPort
from core.scenario import Finding, describe
from core.schema import DefinitionError
from core.schema.godot import ExploreSettings

REPRO_FOLDER = "repro"
DEFAULT_START = "main"  # the start when nightplay.yaml names none: the game as it boots
BOOT_FRAMES = 120  # how long the game runs untouched to see what it shows as it starts
# A run from the boot still in its boot scene presses a button this often, until this frame
# (ADR-0045): menus come first, and a game that is its own boot scene stops being clicked.
MENU_EVERY = 60
MENU_UNTIL = 900


@dataclass(frozen=True)
class ExploreOptions:
    project: Path
    runs: int = 40
    seed: int | None = None  # the campaign's seed; the game's seed comes from nightplay.yaml
    parallel: int | None = None
    keep_going: bool = False  # run every trial instead of stopping at the first failure
    # Findings that do not count: (run index, finding) pairs the base branch showed (G7).
    known: frozenset[tuple[int, Signature]] = frozenset()
    shrink: bool = True  # shrink the first failure and write a repro file
    # These runs instead of the ones drawn from the seed (twin: only the runs asked to
    # be played again, ADR-0028). ``runs`` is not used then.
    trials: tuple[Trial, ...] | None = None
    # What the base shows as it boots (ADR-0043): it neither stops a run nor counts.
    ignore: frozenset[Signature] = frozenset()
    # Press the boot scene's buttons while a run stays in it (ADR-0045).
    menus: bool = False


@dataclass(frozen=True)
class ExploreRun:
    """What one explore did, for callers that need more than the exit code (G7)."""

    code: int
    runs: int = 0
    found: tuple[TrialResult, ...] = ()  # trials with findings
    shrunk: Shrunk | None = None
    repro: Path | None = None

    @property
    def first(self) -> TrialResult | None:
        return min(self.found, key=lambda result: result.trial.index) if self.found else None


def execute_explore(
    options: ExploreOptions,
    *,
    echo: Callable[[str], None],
    factory: GameFactory | None = None,
    clock: ClockPort | None = None,
    environ: Mapping[str, str] = os.environ,
) -> int:
    return run_explore(options, echo=echo, factory=factory, clock=clock, environ=environ).code


def run_explore(
    options: ExploreOptions,
    *,
    echo: Callable[[str], None],
    factory: GameFactory | None = None,
    clock: ClockPort | None = None,
    environ: Mapping[str, str] = os.environ,
) -> ExploreRun:
    clock = clock or SystemClock()
    loaded = _project(options.project, environ, echo)
    if loaded is None:
        return ExploreRun(ExitCode.DEFINITION)
    project, settings = loaded
    starts = _starts(project, settings, echo)
    if starts is None:
        return ExploreRun(ExitCode.DEFINITION)
    if settings.actions == list(BUILT_IN_ACTIONS):
        echo(t(Msg.EXPLORE_BUILT_IN_ACTIONS, actions=", ".join(BUILT_IN_ACTIONS)))
    master = options.seed if options.seed is not None else project.settings.seed
    parallel = options.parallel or settings.parallel
    run_dir = new_run_folder(project.glue / RUNS_FOLDER, clock)
    run = _runner(
        project, run_dir, factory, clock, options.known, options.ignore, menus=options.menus
    )
    echo(
        t(
            Msg.EXPLORE_STARTING,
            runs=options.runs,
            parallel=parallel,
            starts=", ".join(s.name for s in starts),
        )
    )
    found: list[TrialResult] = []
    environment = 0
    done = 0
    batch_size = parallel * 2
    given = options.trials
    total = options.runs if given is None else len(given)
    while done < total and (options.keep_going or not found):
        size = min(batch_size, total - done)
        trials = (
            [
                plan_trial(master, i, settings, starts, project.settings.seed)
                for i in range(done, done + size)
            ]
            if given is None
            else list(given[done : done + size])
        )
        for result in run_batch(trials, run, parallel):
            environment += result.environment is not None
            if result.findings:
                found.append(result)
        done += size
    if not found:
        if environment == done:
            echo(t(Msg.EXPLORE_ALL_ENVIRONMENT, runs=done, detail=_first_environment(run_dir)))
            return ExploreRun(ExitCode.ENVIRONMENT, done)
        echo(t(Msg.EXPLORE_NOTHING, runs=done, environment=environment))
        return ExploreRun(ExitCode.OK, done)
    first = min(found, key=lambda result: result.trial.index)
    echo(
        t(
            Msg.EXPLORE_FOUND,
            index=first.trial.index + 1,
            runs=done,
            count=len(found),
            detail=describe(first.findings[0]),
        )
    )
    if not options.shrink:
        return ExploreRun(ExitCode.FAILED, done, tuple(found))
    small = shrink(first, run, parallel)
    path = _write_repro(project, first, small.trial, master, clock)
    echo(
        t(
            Msg.EXPLORE_SHRUNK,
            before=len(first.trial.moves),
            after=len(small.trial.moves),
            runs=small.runs,
        )
    )
    echo(t(Msg.EXPLORE_REPRO, path=str(path)))
    return ExploreRun(ExitCode.FAILED, done, tuple(found), small, path)


def execute_replay(
    repro_file: Path,
    *,
    repeat: int,
    echo: Callable[[str], None],
    project_dir: Path | None = None,
    factory: GameFactory | None = None,
    clock: ClockPort | None = None,
    environ: Mapping[str, str] = os.environ,
) -> int:
    clock = clock or SystemClock()
    try:
        repro = load(repro_file.read_text(encoding="utf-8"))
    except (OSError, ReproError) as error:
        echo(t(Msg.REPLAY_BAD_FILE, path=str(repro_file), detail=str(error)))
        return ExitCode.DEFINITION
    loaded = _project(project_dir or repro_file.resolve().parent.parent.parent, environ, echo)
    if loaded is None:
        return ExitCode.DEFINITION
    project, _ = loaded
    checkpoint = _replay_checkpoint(repro_file, repro, project)
    trial = repro.trial(checkpoint)
    run_dir = new_run_folder(project.glue / RUNS_FOLDER, clock)
    # A known bug may sit in log.ignore; replaying its own repro must still see it.
    ignore = tuple(p for p in project.log_ignore if not re.search(p, repro.finding.message))
    run = _runner(replace(project, log_ignore=ignore), run_dir, factory, clock)
    target = (repro.finding.watcher, repro.finding.name, repro.finding.scene)
    same = 0
    for index, result in enumerate(run_batch([trial] * repeat, run, 1), start=1):
        signature = result.signature
        hit = (
            signature is not None and (signature.watcher, signature.name, signature.scene) == target
        )
        same += hit
        if not hit:
            echo(
                t(
                    Msg.REPLAY_MISSED,
                    index=index,
                    total=repeat,
                    detail=describe(result.findings[0]) if result.findings else "-",
                )
            )
    echo(
        t(
            Msg.REPLAY_SUMMARY,
            same=same,
            total=repeat,
            moves=len(trial.moves),
            name=repro.finding.name,
        )
    )
    return ExitCode.OK if same == repeat else ExitCode.FAILED


def _replay_checkpoint(repro_file: Path, repro: Repro, project: GodotProject) -> str | None:
    """The copy next to the repro, else the project's checkpoint for the same start."""
    if repro.checkpoint_file is None:
        return None
    beside = repro_file.parent / repro.checkpoint_file
    if beside.is_file():
        return str(beside)
    for start in project.settings.explore.starts:
        if start.name == repro.start_name and start.checkpoint is not None:
            return str(project.glue / CHECKPOINTS_FOLDER / f"{start.checkpoint}.cfg")
    return str(beside)


def _project(
    folder: Path, environ: Mapping[str, str], echo: Callable[[str], None]
) -> tuple[GodotProject, ExploreSettings] | None:
    try:
        project = load_godot_project(folder, environ)
    except (ProjectError, DefinitionError) as error:
        echo(str(error))
        return None
    if not project.settings.explore.actions:
        echo(
            t(
                Msg.EXPLORE_NO_ACTIONS,
                project=str(project.game / "project.godot"),
                path=str(project.glue / "nightplay.yaml"),
            )
        )
        return None
    return project, project.settings.explore


def plan_explore(
    options: ExploreOptions, *, echo: Callable[[str], None], environ: Mapping[str, str]
) -> tuple[tuple[Trial, ...], ExploreSettings] | None:
    """The runs ``run_explore`` would draw for ``options``, without running them."""
    loaded = _project(options.project, environ, echo)
    if loaded is None:
        return None
    project, settings = loaded
    starts = _starts(project, settings, echo)
    if starts is None:
        return None
    master = options.seed if options.seed is not None else project.settings.seed
    trials = tuple(
        plan_trial(master, i, settings, starts, project.settings.seed) for i in range(options.runs)
    )
    return trials, settings


def _starts(
    project: GodotProject, settings: ExploreSettings, echo: Callable[[str], None]
) -> list[StartChoice] | None:
    commands = tuple((c.command, dict(c.args)) for c in settings.commands)
    if not settings.starts:
        # The game as it boots: the probe's boot scene opens project.godot's main scene,
        # so nothing has to be loaded or asked of the game's glue (ADR-0023).
        return [StartChoice(DEFAULT_START, None, None, False, commands)]
    out = []
    for start in settings.starts:
        path = None
        if start.checkpoint is not None:
            file = project.glue / CHECKPOINTS_FOLDER / f"{start.checkpoint}.cfg"
            if not file.is_file():
                echo(t(Msg.EXPLORE_NO_CHECKPOINT, name=start.checkpoint, path=str(file)))
                return None
            path = str(file)
        out.append(StartChoice(start.name, path, start.at, start.vary_seed, commands))
    return out


def _runner(
    project: GodotProject,
    run_dir: Path,
    factory: GameFactory | None,
    clock: ClockPort,
    known: frozenset[tuple[int, Signature]] = frozenset(),
    ignore: frozenset[Signature] = frozenset(),
    *,
    stop: bool = True,
    menus: bool = False,
) -> Callable[[Trial], TrialResult]:
    make = factory or (lambda config, c: GodotGame(config, c))
    counter = iter(range(1_000_000_000))

    def run(trial: Trial) -> TrialResult:
        log_dir = run_dir / f"t{trial.index:04d}-{next(counter):04d}"
        game = make(game_config(project, log_dir), clock)
        result = run_trial(
            game,
            trial,
            clock,
            chunk_frames=project.settings.chunk_frames,
            log_ignore=project.log_ignore,
            run_id=log_dir.name,
            log_dir=str(log_dir),
            ignore=ignore,
            stop=stop,
            menu_every=MENU_EVERY if menus else 0,
            menu_until=MENU_UNTIL,
        )
        if not known:
            return result
        new = tuple(f for f in result.findings if (trial.index, Signature.of(f)) not in known)
        return replace(result, findings=new)

    return run


def boot_findings(
    project: GodotProject,
    *,
    factory: GameFactory | None,
    clock: ClockPort,
    frames: int = BOOT_FRAMES,
) -> tuple[Finding, ...]:
    """What the game shows when it boots into its main scene and nothing is pressed.

    Every finding of those frames is kept (the run does not stop at the first one). A
    twin run passes them over in every version's explore runs (ADR-0043).
    """
    run_dir = new_run_folder(project.glue / RUNS_FOLDER, clock)
    run = _runner(project, run_dir, factory, clock, stop=False)
    return run(Trial(0, Start(DEFAULT_START, project.settings.seed), (), frames)).findings


def _write_repro(
    project: GodotProject, first: TrialResult, small: Trial, master: int, clock: ClockPort
) -> Path:
    finding = first.findings[0]
    folder = project.glue / REPRO_FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    stem = f"{clock.now().astimezone().strftime('%Y%m%d-%H%M%S')}_{finding.watcher.value}"
    checkpoint_file = None
    if small.start.checkpoint is not None:
        checkpoint_file = f"{stem}.cfg"
        shutil.copyfile(small.start.checkpoint, folder / checkpoint_file)
    repro = Repro(
        created_at=clock.now().astimezone().isoformat(timespec="seconds"),
        game_commit=game_commit(project.game),
        master_seed=master,
        trial_index=first.trial.index,
        original_moves=len(first.trial.moves),
        start_name=small.start.name,
        seed=small.start.seed,
        checkpoint_file=checkpoint_file,
        at=small.start.at,
        commands=tuple((name, dict(args)) for name, args in small.start.commands),
        frames=small.frames,
        moves=small.moves,
        finding=FindingNote(
            finding.watcher, finding.name, finding.scene, finding.frame, finding.message
        ),
    )
    path = folder / f"{stem}.json"
    path.write_text(dump(repro), encoding="utf-8")
    return path


def _first_environment(run_dir: Path) -> str:
    return str(run_dir)
