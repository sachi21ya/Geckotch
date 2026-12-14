"""``nightplay verify``: run a Godot game's scenarios with the watchers on (G2, ADR-0016).

Exit codes as for ``nightplay run``: 0 all passed, 1 something failed, 2 the project or
its definitions are wrong, 3 the game could not start. The screen output stays within
20 lines; the evidence goes to the run folder.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path

from adapters.clock_system import SystemClock
from adapters.device_godot import GodotConfig, GodotGame
from apps.cli.godot_project import (
    RUNS_FOLDER,
    GodotProject,
    ProjectError,
    game_config,
    load_godot_project,
    load_scenarios,
)
from apps.cli.run import ExitCode, new_run_folder, result_label
from apps.report import render_report
from core.i18n import Msg, t
from core.model import ArtifactRef, GameLaunch
from core.ports import ClockPort, SteppedGamePort
from core.recorder import JSON, AttemptRecord
from core.records import dumps
from core.runner import AttemptReport, RunSummary, TestReport
from core.scenario import RunSettings, ScenarioRunner, judge_scenario, to_execution_result
from core.schema import DefinitionError, ScenarioDefinition
from core.verifier import Category, Status, conclude, should_retry
from core.verifier.model import Verdict

MAX_DETAILS = 3  # failing scenarios described on screen; the rest are in the report
TEXT = "text/plain"

type GameFactory = Callable[[GodotConfig, ClockPort], SteppedGamePort]


@dataclass(frozen=True)
class VerifyOptions:
    project: Path
    render: bool = False
    scenarios: tuple[str, ...] = ()
    repeat: int = 1
    out: Path | None = None
    seed: int | None = None
    # Scenarios from this folder instead of the game's own (the twin, ADR-0058).
    scenario_dir: Path | None = None


@dataclass(frozen=True)
class VerifyRun:
    """What one verify did, for callers that need more than the exit code (G7)."""

    code: int
    reports: tuple[TestReport, ...] = ()


def execute_verify(
    options: VerifyOptions,
    *,
    echo: Callable[[str], None],
    factory: GameFactory | None = None,
    clock: ClockPort | None = None,
    environ: Mapping[str, str] = os.environ,
) -> int:
    return run_verify(options, echo=echo, factory=factory, clock=clock, environ=environ).code


def run_verify(
    options: VerifyOptions,
    *,
    echo: Callable[[str], None],
    factory: GameFactory | None = None,
    clock: ClockPort | None = None,
    environ: Mapping[str, str] = os.environ,
) -> VerifyRun:
    clock = clock or SystemClock()
    try:
        project = load_godot_project(options.project, environ)
        if options.scenario_dir is not None:
            project = replace(project, scenarios=load_scenarios(options.scenario_dir))
    except (ProjectError, DefinitionError) as error:
        echo(str(error))
        return VerifyRun(ExitCode.DEFINITION)
    selected = _select(project, options.scenarios, echo)
    if selected is None:
        return VerifyRun(ExitCode.DEFINITION)
    run_dir = new_run_folder(options.out or project.glue / RUNS_FOLDER, clock)
    mode = t(Msg.VERIFY_MODE_RENDER if options.render else Msg.VERIFY_MODE_HEADLESS)
    echo(t(Msg.VERIFY_STARTING, count=len(selected), game=project.game.name, mode=mode))
    make = factory or (lambda config, c: GodotGame(config, c))
    started_at, t0 = clock.now(), clock.monotonic()
    reports: list[TestReport] = []
    for repetition in range(1, options.repeat + 1):
        batch_t0 = clock.monotonic()
        batch = [
            _run_scenario(project, scenario, path, options, run_dir, repetition, make, clock)
            for scenario, path in selected
        ]
        reports.extend(batch)
        _echo_batch(batch, repetition, options.repeat, clock.monotonic() - batch_t0, run_dir, echo)
    summary = RunSummary(
        run_id=run_dir.name,
        started_at=started_at,
        duration_s=clock.monotonic() - t0,
        target=str(project.game),
        parameters={"render": str(options.render), "repeat": str(options.repeat)},
        tests=tuple(reports),
    )
    (run_dir / "run.json").write_bytes(dumps(summary))
    report = render_report(summary, run_dir)
    statuses = [item.outcome.status for item in reports]
    echo(
        t(
            Msg.CLI_SUMMARY,
            passed=statuses.count(Status.PASSED),
            flaky=statuses.count(Status.FLAKY),
            failed=statuses.count(Status.FAILED),
            total=len(statuses),
        )
    )
    echo(t(Msg.CLI_REPORT, path=str(report)))
    failures = [item for item in reports if item.outcome.status is Status.FAILED]
    if not failures:
        return VerifyRun(ExitCode.OK, tuple(reports))
    if all(item.outcome.category is Category.ENVIRONMENT for item in failures):
        return VerifyRun(ExitCode.ENVIRONMENT, tuple(reports))
    return VerifyRun(ExitCode.FAILED, tuple(reports))


def _select(
    project: GodotProject, wanted: tuple[str, ...], echo: Callable[[str], None]
) -> list[tuple[ScenarioDefinition, Path]] | None:
    known = {scenario.id for scenario, _ in project.scenarios}
    unknown = [name for name in wanted if name not in known]
    for name in unknown:
        echo(t(Msg.VERIFY_UNKNOWN_SCENARIO, scenario=name))
    if unknown:
        return None
    chosen = [item for item in project.scenarios if not wanted or item[0].id in wanted]
    if not chosen:
        echo(t(Msg.VERIFY_NO_SCENARIOS, path=str(project.glue)))
        return None
    return chosen


def _run_scenario(
    project: GodotProject,
    scenario: ScenarioDefinition,
    path: Path,
    options: VerifyOptions,
    run_dir: Path,
    repetition: int,
    make: GameFactory,
    clock: ClockPort,
) -> TestReport:
    settings = project.settings
    seed = options.seed if options.seed is not None else settings.seed
    verdicts: list[Verdict] = []
    attempts: list[AttemptReport] = []
    while not verdicts or should_retry(verdicts):
        number = len(verdicts) + 1
        prefix = f"{scenario.id}/r{repetition}-a{number}"
        config = game_config(project, run_dir / prefix)
        runner = ScenarioRunner(
            make(config, clock),
            clock,
            RunSettings(chunk_frames=settings.chunk_frames, log_ignore=project.log_ignore),
        )
        launch = GameLaunch(seed=seed, render=options.render, run_id=f"{run_dir.name}-{prefix}")
        run = runner.run(scenario, launch)
        verdict = judge_scenario(scenario, run, project.log_ignore)
        (run_dir / prefix).mkdir(parents=True, exist_ok=True)
        (run_dir / prefix / "result.json").write_bytes(dumps(run))
        record = AttemptRecord(
            prefix=prefix,
            steps=(),
            logs=ArtifactRef(f"{prefix}/godot_stderr.log", TEXT),
            result=ArtifactRef(f"{prefix}/result.json", JSON),
            video=None,
        )
        verdicts.append(verdict)
        attempts.append(AttemptReport(number, to_execution_result(run), verdict, record))
    return TestReport(
        test_id=scenario.id,
        title=scenario.title,
        source=path.name,
        tags=tuple(scenario.tags),
        outcome=conclude(verdicts),
        attempts=tuple(attempts),
    )


def _echo_batch(
    batch: list[TestReport],
    repetition: int,
    repeat: int,
    seconds: float,
    run_dir: Path,
    echo: Callable[[str], None],
) -> None:
    failed = [report for report in batch if report.outcome.status is Status.FAILED]
    if repeat > 1:
        echo(
            t(
                Msg.VERIFY_REPEAT_LINE,
                index=repetition,
                total=repeat,
                passed=len(batch) - len(failed),
                failed=len(failed),
                seconds=f"{seconds:.1f}",
            )
        )
    else:
        for index, report in enumerate(batch, start=1):
            echo(
                t(
                    Msg.CLI_PROGRESS,
                    index=index,
                    total=len(batch),
                    test=report.test_id,
                    result=result_label(report),
                    seconds=f"{report.duration_s:.1f}",
                )
            )
    for report in failed[:MAX_DETAILS]:
        reason = report.outcome.reasons[0] if report.outcome.reasons else ""
        last = report.attempts[-1].record
        evidence = run_dir / last.prefix
        echo(t(Msg.VERIFY_DETAIL, scenario=report.test_id, reason=reason))
        echo(t(Msg.VERIFY_EVIDENCE, path=str(evidence)))
    if len(failed) > MAX_DETAILS:
        echo(t(Msg.VERIFY_MORE, count=len(failed) - MAX_DETAILS))
