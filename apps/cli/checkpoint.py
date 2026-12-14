"""``nightplay checkpoint`` and ``nightplay jump`` (G3, ADR-0017).

checkpoint: start the game headless, bring it to a moment (a game checkpoint id, or a
scenario up to one of its steps), and save it under nightplay/checkpoints/<name>.
jump: start the game from that file. By default with frames drawn, and then the
frames are let go so a person can play on; --check only compares and closes.
"""

from __future__ import annotations

import os
import subprocess
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from adapters.clock_system import SystemClock
from adapters.device_godot import GodotConfig, GodotGame
from apps.cli.godot_project import (
    RUNS_FOLDER,
    GodotProject,
    ProjectError,
    game_config,
    load_godot_project,
)
from apps.cli.run import ExitCode, new_run_folder
from apps.cli.verify import GameFactory
from core.i18n import Msg, t
from core.model import GameLaunch, JsonValue
from core.ports import (
    ClockPort,
    GameStoppedError,
    ProbeCommandError,
    RunEnvironmentError,
    SteppedGamePort,
)
from core.scenario import Finding, RunSettings, ScenarioRunner
from core.scenario.checkpoint import (
    META_SUFFIX,
    STATE_SUFFIX,
    CheckpointMeta,
    CheckpointMetaError,
    differences,
    dump_meta,
    load_meta,
)
from core.schema import DefinitionError

CHECKPOINTS_FOLDER = "checkpoints"
JUMP_COMMAND = "checkpoint.jump"  # the game's own checkpoints, for --at
MAX_SHOWN = 5


@dataclass(frozen=True)
class CheckpointOptions:
    project: Path
    name: str
    at: str | None = None
    scenario: str | None = None
    step: str | None = None
    frames: int = 0
    seed: int | None = None


@dataclass(frozen=True)
class CheckpointRun:
    """What one checkpoint did, for callers that need more than the exit code (G7)."""

    code: int
    problem: str | None = None  # why nothing was saved, for people
    finding: Finding | None = None  # the watcher finding that stopped the scenario


@dataclass(frozen=True)
class JumpOptions:
    project: Path
    name: str
    check: bool = False
    repeat: int = 1
    headless: bool = False


def checkpoint_paths(project: GodotProject, name: str) -> tuple[Path, Path]:
    folder = project.glue / CHECKPOINTS_FOLDER
    return folder / f"{name}{STATE_SUFFIX}", folder / f"{name}{META_SUFFIX}"


def execute_checkpoint(
    options: CheckpointOptions,
    *,
    echo: Callable[[str], None],
    factory: GameFactory | None = None,
    clock: ClockPort | None = None,
    environ: Mapping[str, str] = os.environ,
) -> int:
    return run_checkpoint(options, echo=echo, factory=factory, clock=clock, environ=environ).code


def run_checkpoint(
    options: CheckpointOptions,
    *,
    echo: Callable[[str], None],
    factory: GameFactory | None = None,
    clock: ClockPort | None = None,
    environ: Mapping[str, str] = os.environ,
) -> CheckpointRun:
    clock = clock or SystemClock()
    if (options.at is None) == (options.scenario is None):
        echo(t(Msg.CHECKPOINT_NEED_SOURCE))
        return CheckpointRun(ExitCode.DEFINITION)
    try:
        project = load_godot_project(options.project, environ)
    except (ProjectError, DefinitionError) as error:
        echo(str(error))
        return CheckpointRun(ExitCode.DEFINITION)
    state_file, meta_file = checkpoint_paths(project, options.name)
    state_file.parent.mkdir(parents=True, exist_ok=True)
    seed = options.seed if options.seed is not None else project.settings.seed
    run_dir = new_run_folder(project.glue / RUNS_FOLDER, clock)
    game = (factory or _godot)(game_config(project, run_dir / f"checkpoint-{options.name}"), clock)
    launch = GameLaunch(seed=seed, run_id=f"{run_dir.name}-checkpoint")
    saved: dict[str, JsonValue] = {}
    scene = ""

    def save(on: SteppedGamePort) -> None:
        nonlocal scene
        if options.frames:
            on.advance(options.frames, [])
        scene = on.save_state(str(state_file))
        saved.update(on.read_state(on.state_paths()))

    try:
        if options.at is not None:
            source = f"at:{options.at}"
            game.launch(launch)
            try:
                game.run_command(JUMP_COMMAND, {"id": options.at})
                save(game)
            finally:
                game.close()
        else:
            source, problem, finding = _from_scenario(project, options, game, clock, launch, save)
            if problem is not None:
                echo(problem)
                return CheckpointRun(ExitCode.FAILED, problem, finding)
    except ProbeCommandError as error:
        echo(t(Msg.CHECKPOINT_FAILED, detail=str(error)))
        return CheckpointRun(ExitCode.FAILED, str(error))
    except (RunEnvironmentError, GameStoppedError) as error:
        echo(t(Msg.CHECKPOINT_FAILED, detail=str(error)))
        return CheckpointRun(ExitCode.ENVIRONMENT, str(error))
    meta = CheckpointMeta(
        name=options.name,
        scene=scene,
        seed=seed,
        created_at=clock.now().isoformat(timespec="seconds"),
        source=source,
        game_commit=game_commit(project.game),
        state=saved,
    )
    meta_file.write_text(dump_meta(meta), encoding="utf-8")
    echo(
        t(
            Msg.CHECKPOINT_SAVED,
            name=options.name,
            scene=scene,
            count=len(saved),
            path=str(state_file),
        )
    )
    return CheckpointRun(ExitCode.OK)


def _from_scenario(
    project: GodotProject,
    options: CheckpointOptions,
    game: SteppedGamePort,
    clock: ClockPort,
    launch: GameLaunch,
    save: Callable[[SteppedGamePort], None],
) -> tuple[str, str | None, Finding | None]:
    found = [
        item for item, _ in (*project.scenarios, *project.setups) if item.id == options.scenario
    ]
    if not found:
        return "", t(Msg.VERIFY_UNKNOWN_SCENARIO, scenario=options.scenario), None
    scenario = found[0]
    ids = [step.id for step in scenario.steps]
    last = options.step or ids[-1]
    if last not in ids:
        return "", t(Msg.CHECKPOINT_UNKNOWN_STEP, step=last, scenario=scenario.id), None
    upto = scenario.model_copy(
        update={"steps": scenario.steps[: ids.index(last) + 1], "asserts": []}
    )
    runner = ScenarioRunner(
        game, clock, RunSettings(project.settings.chunk_frames, project.log_ignore)
    )
    run = runner.run(upto, launch, before_close=save)
    if run.failure is not None or run.findings:
        detail = (
            run.findings[0].message if run.findings else run.failure.detail if run.failure else ""
        )
        problem = t(Msg.CHECKPOINT_SCENARIO_FAILED, scenario=scenario.id, detail=detail)
        return "", problem, run.findings[0] if run.findings else None
    return f"scenario:{scenario.id}/{last}", None, None


def execute_jump(
    options: JumpOptions,
    *,
    echo: Callable[[str], None],
    factory: GameFactory | None = None,
    clock: ClockPort | None = None,
    environ: Mapping[str, str] = os.environ,
) -> int:
    clock = clock or SystemClock()
    try:
        project = load_godot_project(options.project, environ)
    except (ProjectError, DefinitionError) as error:
        echo(str(error))
        return ExitCode.DEFINITION
    state_file, meta_file = checkpoint_paths(project, options.name)
    if not state_file.is_file() or not meta_file.is_file():
        echo(t(Msg.JUMP_NO_CHECKPOINT, name=options.name, path=str(state_file)))
        return ExitCode.DEFINITION
    try:
        meta = load_meta(meta_file.read_text(encoding="utf-8"))
    except CheckpointMetaError as error:
        echo(t(Msg.JUMP_BAD_META, path=str(meta_file), detail=str(error)))
        return ExitCode.DEFINITION
    commit = game_commit(project.game)
    if meta.game_commit and commit and commit != meta.game_commit:
        echo(t(Msg.JUMP_OTHER_COMMIT, saved=meta.game_commit[:7], now=commit[:7]))
    run_dir = new_run_folder(project.glue / RUNS_FOLDER, clock)
    matched, slowest = 0, 0.0
    for index in range(1, options.repeat + 1):
        play_on = not options.check and index == options.repeat
        render = play_on and not options.headless
        config = game_config(project, run_dir / f"jump-{options.name}-{index}")
        game = (factory or _godot)(config, clock)
        t0 = clock.monotonic()
        try:
            game.launch(
                GameLaunch(seed=meta.seed, render=render, run_id=f"{run_dir.name}-jump{index}")
            )
            scene = game.load_state(str(state_file))
            now = game.read_state(list(meta.state))
            seconds = clock.monotonic() - t0
            if play_on:
                game.release()
        except ProbeCommandError as error:
            echo(t(Msg.JUMP_FAILED, detail=str(error)))
            game.close()
            return ExitCode.FAILED
        except (RunEnvironmentError, GameStoppedError) as error:
            echo(t(Msg.JUMP_FAILED, detail=str(error)))
            game.close()
            return ExitCode.ENVIRONMENT
        game.close()
        slowest = max(slowest, seconds)
        diffs = differences(meta.state, now)
        if not diffs:
            matched += 1
        if options.repeat == 1 or diffs:
            echo(
                t(
                    Msg.JUMP_ARRIVED,
                    index=index,
                    total=options.repeat,
                    seconds=f"{seconds:.1f}",
                    scene=scene,
                    count=len(meta.state) - len(diffs),
                    all=len(meta.state),
                )
            )
        for path, (before, after) in list(diffs.items())[:MAX_SHOWN]:
            echo(t(Msg.JUMP_DIFF, path=path, saved=str(before), now=str(after)))
    if options.repeat > 1:
        echo(t(Msg.JUMP_SUMMARY, matched=matched, total=options.repeat, seconds=f"{slowest:.1f}"))
    if not options.check:
        echo(t(Msg.JUMP_PLAY_ON))
    return ExitCode.OK if matched == options.repeat else ExitCode.FAILED


def game_commit(game_dir: Path) -> str | None:
    """The game's git commit, recorded so a jump can warn when the code has moved."""
    try:
        done = subprocess.run(
            ["git", "-C", str(game_dir), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout.strip() or None if done.returncode == 0 else None


def _godot(config: GodotConfig, clock: ClockPort) -> SteppedGamePort:
    return GodotGame(config, clock)
