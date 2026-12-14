"""``nightplay selftest``: Phase 0 acceptance on the web test game (T0-9, ADR-0011).

Runs the project's tests N times without bugs (seeds 1..N, popups alternating between
the default delays and all-at-once) and once per planted bug, then reports false
alarms, instability and detections. Exit code 0 when the acceptance criteria hold,
1 when they do not, 2 for definition errors, 3 when the browser cannot start.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from adapters.clock_system import SystemClock
from adapters.store_fs import FsArtifactStore, FsDefinitionStore
from adapters.video_ffmpeg import FfmpegVideoEncoder
from apps.cli.run import ExitCode, Game, GameFactory, new_run_folder, open_web_game, result_label
from apps.report import render_report
from core.i18n import Msg, t
from core.model import JsonValue, LaunchOptions
from core.ports import ClockPort, RunEnvironmentError, VideoEncoderPort
from core.records import dumps
from core.runner import RunSummary, SuiteRunner
from core.schema import DefinitionError
from core.selftest import (
    BugRun,
    CleanRun,
    PopupMode,
    SelftestResult,
    bug_parameters,
    clean_parameters,
    evaluate,
    load_selftest_plan,
    popup_mode,
    unknown_tests,
)
from core.suite import Suite, load_suite
from core.verifier import Status

DEFAULT_PROJECT = Path("fixtures") / "web-game" / "nightplay"
PLAN_FILE = "selftest.yaml"


@dataclass(frozen=True)
class SelftestOptions:
    project: Path = DEFAULT_PROJECT
    web: str | None = None
    repeat: int = 20
    out: Path | None = None
    headed: bool = False


def execute_selftest(
    options: SelftestOptions,
    *,
    echo: Callable[[str], None],
    game_factory: GameFactory | None = None,
    clock: ClockPort | None = None,
    video: VideoEncoderPort | None = None,
) -> int:
    clock = clock or SystemClock()
    try:
        suite = load_suite(FsDefinitionStore(options.project))
        plan_file = options.project / PLAN_FILE
        plan = load_selftest_plan(plan_file.read_text(encoding="utf-8-sig"), PLAN_FILE)
    except DefinitionError as error:
        echo(str(error))
        return ExitCode.DEFINITION
    missing = unknown_tests(plan, list(suite.test_sources))
    if missing:
        for test_id in missing:
            echo(t(Msg.SELFTEST_UNKNOWN_TEST, test=test_id))
        return ExitCode.DEFINITION

    web = options.web or (options.project.parent / "index.html").resolve().as_uri()
    out = new_run_folder(options.out or options.project / ".nightplay" / "selftest", clock)
    echo(
        t(Msg.SELFTEST_STARTING, repeat=options.repeat, bugs=len(plan.bugs), tests=len(suite.tests))
    )
    factory = game_factory or open_web_game
    encoder = video if video is not None else FfmpegVideoEncoder()
    clean: list[CleanRun] = []
    bugs: list[BugRun] = []
    try:
        with factory(web, not options.headed) as game:
            for number in range(1, options.repeat + 1):
                label = f"clean-{number:02d}"
                summary = _run(
                    game, suite, clock, encoder, out / label, web, clean_parameters(number)
                )
                clean.append(CleanRun(number, summary))
                echo(_clean_line(number, options.repeat, summary))
            for bug in plan.bugs:
                summary = _run(
                    game, suite, clock, encoder, out / f"bug-{bug}", web, bug_parameters(bug)
                )
                bugs.append(BugRun(bug, summary))
    except RunEnvironmentError as error:
        echo(t(Msg.CLI_BROWSER_FAILED, detail=str(error)))
        return ExitCode.ENVIRONMENT

    result = evaluate(clean, bugs, plan)
    for line in _result_lines(result, plan.bugs):
        echo(line)
    (out / "selftest.json").write_bytes(dumps(_document(result, plan.bugs)))
    echo(t(Msg.SELFTEST_RESULT, path=str(out)))
    return ExitCode.OK if result.accepted else ExitCode.FAILED


def _run(
    game: Game,
    suite: Suite,
    clock: ClockPort,
    video: VideoEncoderPort,
    folder: Path,
    web: str,
    parameters: Mapping[str, str],
) -> RunSummary:
    folder.mkdir(parents=True)
    runner = SuiteRunner(game.device, game.probe, clock, FsArtifactStore(folder), video=video)
    summary = runner.run(
        suite, suite.tests, run_id=folder.name, target=web, launch=LaunchOptions(parameters)
    )
    (folder / "run.json").write_bytes(dumps(summary))
    render_report(summary, folder)
    return summary


def _clean_line(number: int, total: int, summary: RunSummary) -> str:
    passed = sum(1 for report in summary.tests if report.outcome.status is Status.PASSED)
    popups = (
        t(Msg.SELFTEST_POPUPS_FORCED)
        if popup_mode(number) is PopupMode.FORCED
        else t(Msg.SELFTEST_POPUPS_DEFAULT)
    )
    return t(
        Msg.SELFTEST_CLEAN_RUN,
        number=number,
        total=total,
        seed=number,
        popups=popups,
        passed=passed,
        count=len(summary.tests),
        seconds=f"{summary.duration_s:.1f}",
    )


def _result_lines(result: SelftestResult, expected: Mapping[str, list[str]]) -> list[str]:
    lines = []
    for run in result.bugs:
        found = result.detected.get(run.bug, ())
        if found:
            lines.append(t(Msg.SELFTEST_BUG_DETECTED, bug=run.bug, tests=", ".join(found)))
        else:
            lines.append(t(Msg.SELFTEST_BUG_MISSED, bug=run.bug))
    lines.append(
        t(
            Msg.SELFTEST_TOTALS,
            false_alarms=len(result.false_alarms),
            false_alarm_rate=f"{result.false_alarm_rate * 100:.1f}",
            unstable=len(result.unstable),
            detected=len(result.detected) - len(result.missed),
            bugs=len(result.detected),
            detection_rate=f"{result.detection_rate * 100:.0f}",
        )
    )
    for finding in result.false_alarms:
        lines.append(
            t(
                Msg.SELFTEST_FALSE_ALARM,
                run=finding.run,
                test=finding.report.test_id,
                result=result_label(finding.report),
            )
        )
    for finding in result.unstable:
        lines.append(
            t(
                Msg.SELFTEST_UNSTABLE,
                run=finding.run,
                test=finding.report.test_id,
                result=result_label(finding.report),
            )
        )
    for bug in result.missed:
        lines.append(t(Msg.SELFTEST_MISSED, bug=bug, tests=", ".join(expected[bug])))
    lines.append(t(Msg.SELFTEST_ACCEPTED if result.accepted else Msg.SELFTEST_REJECTED))
    return lines


def _document(result: SelftestResult, expected: Mapping[str, list[str]]) -> dict[str, JsonValue]:
    """selftest.json: what CI keeps and compares between runs."""
    return {
        "accepted": result.accepted,
        "false_alarm_rate": result.false_alarm_rate,
        "detection_rate": result.detection_rate,
        "clean_runs": [
            {
                "run": run.label,
                "seed": run.number,
                "popups": popup_mode(run.number).value,
                "passed": sum(1 for r in run.summary.tests if r.outcome.status is Status.PASSED),
                "tests": len(run.summary.tests),
            }
            for run in result.clean
        ],
        "bug_runs": [
            {
                "bug": run.bug,
                "expected": list(expected[run.bug]),
                "detected_by": list(result.detected[run.bug]),
            }
            for run in result.bugs
        ],
        "false_alarms": [{"run": f.run, "test": f.report.test_id} for f in result.false_alarms],
        "unstable": [
            {"run": f.run, "test": f.report.test_id, "status": f.report.outcome.status.value}
            for f in result.unstable
        ],
    }
