"""``nightplay run``: load the project, run the tests, write the report (T0-8, ADR-0010).

Exit codes (Q4): 0 every test passed (flaky and environment retries included),
1 some test failed, 2 the definitions or options are wrong or no test matched,
3 the environment could not start.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from enum import IntEnum
from pathlib import Path
from typing import Protocol

from adapters.clock_system import SystemClock
from adapters.device_web import WebGame
from adapters.store_fs import FsArtifactStore, FsDefinitionStore
from adapters.video_ffmpeg import FfmpegVideoEncoder
from apps.report import render_report
from core.i18n import Msg, t
from core.model import LaunchOptions
from core.ports import ClockPort, DevicePort, ProbePort, RunEnvironmentError, VideoEncoderPort
from core.records import dumps
from core.runner import RunSummary, SuiteRunner, TestReport
from core.schema import DefinitionError, TestDefinition
from core.suite import load_suite
from core.verifier import Status

RUNS_FOLDER = Path(".nightplay") / "runs"


class ExitCode(IntEnum):
    OK = 0
    FAILED = 1
    DEFINITION = 2
    ENVIRONMENT = 3


@dataclass(frozen=True)
class RunOptions:
    project: Path
    web: str
    tests: tuple[str, ...] = ()
    tags: tuple[str, ...] = ()
    params: tuple[str, ...] = ()
    out: Path | None = None
    headed: bool = False


class Game(Protocol):
    @property
    def device(self) -> DevicePort: ...

    @property
    def probe(self) -> ProbePort: ...


# Opens the game for (url, headless); the device and probe live while it is open.
type GameFactory = Callable[[str, bool], AbstractContextManager[Game]]


@contextmanager
def open_web_game(url: str, headless: bool) -> Iterator[Game]:
    with WebGame(url, headless=headless) as game:
        yield game


def execute_run(
    options: RunOptions,
    *,
    echo: Callable[[str], None],
    game_factory: GameFactory | None = None,
    clock: ClockPort | None = None,
    video: VideoEncoderPort | None = None,
) -> int:
    clock = clock or SystemClock()
    try:
        parameters = parse_parameters(options.params)
    except ValueError as error:
        echo(t(Msg.CLI_BAD_PARAM, value=str(error)))
        return ExitCode.DEFINITION
    try:
        suite = load_suite(FsDefinitionStore(options.project))
    except DefinitionError as error:
        echo(str(error))
        return ExitCode.DEFINITION
    unknown = [test_id for test_id in options.tests if test_id not in suite.test_sources]
    if unknown:
        for test_id in unknown:
            echo(t(Msg.CLI_UNKNOWN_TEST, test=test_id))
        return ExitCode.DEFINITION
    selected = select_tests(suite.tests, options.tests, options.tags)
    if not selected:
        echo(t(Msg.CLI_NO_TESTS))
        return ExitCode.DEFINITION

    run_dir = new_run_folder(options.out or options.project / RUNS_FOLDER, clock)
    echo(t(Msg.CLI_STARTING, count=len(selected), target=options.web))
    factory = game_factory or open_web_game
    try:
        with factory(options.web, not options.headed) as game:
            runner = SuiteRunner(
                game.device,
                game.probe,
                clock,
                FsArtifactStore(run_dir),
                video=video if video is not None else FfmpegVideoEncoder(),
            )
            summary = runner.run(
                suite,
                selected,
                run_id=run_dir.name,
                target=options.web,
                launch=LaunchOptions(parameters),
                progress=lambda index, total, report: echo(_progress(index, total, report)),
            )
    except RunEnvironmentError as error:
        echo(t(Msg.CLI_BROWSER_FAILED, detail=str(error)))
        return ExitCode.ENVIRONMENT

    (run_dir / "run.json").write_bytes(dumps(summary))
    report = render_report(summary, run_dir)
    echo(_summary_line(summary))
    echo(t(Msg.CLI_REPORT, path=str(report)))
    return ExitCode.OK if summary.all_passed else ExitCode.FAILED


def parse_parameters(values: Sequence[str]) -> dict[str, str]:
    parameters = {}
    for value in values:
        key, separator, item = value.partition("=")
        if not separator or not key.strip():
            raise ValueError(value)
        parameters[key.strip()] = item
    return parameters


def select_tests(
    tests: Sequence[TestDefinition], ids: Sequence[str], tags: Sequence[str]
) -> list[TestDefinition]:
    """Tests named by ``ids``, or with any of ``tags``; everything when neither is given."""
    chosen = [test for test in tests if not ids or test.id in ids]
    return [test for test in chosen if not tags or set(tags) & set(test.tags)]


def new_run_folder(base: Path, clock: ClockPort) -> Path:
    """A new folder named by the time; ``-2``, ``-3``... for runs in the same second.

    Making the folder is the check, so two runs that start at once (explore, eval,
    an MCP client) never get the same one (R0).
    """
    stamp = clock.now().astimezone().strftime("%Y%m%d-%H%M%S")
    base.mkdir(parents=True, exist_ok=True)
    number = 1
    while True:
        candidate = base / (stamp if number == 1 else f"{stamp}-{number}")
        try:
            candidate.mkdir()
        except FileExistsError:
            number += 1
            continue
        return candidate


def _progress(index: int, total: int, report: TestReport) -> str:
    return t(
        Msg.CLI_PROGRESS,
        index=index,
        total=total,
        test=report.test_id,
        result=result_label(report),
        seconds=f"{report.duration_s:.1f}",
    )


def result_label(report: TestReport) -> str:
    outcome = report.outcome
    if outcome.status is Status.PASSED:
        retried = len(report.attempts) > 1
        return t(Msg.CLI_RESULT_RETRIED if retried else Msg.CLI_RESULT_PASSED)
    if outcome.status is Status.FLAKY:
        return t(Msg.CLI_RESULT_FLAKY)
    category = outcome.category.label if outcome.category is not None else ""
    if outcome.confidence is None:
        return t(Msg.CLI_RESULT_FAILED, category=category)
    return t(
        Msg.CLI_RESULT_FAILED_CONFIDENCE, category=category, confidence=outcome.confidence.label
    )


def _summary_line(summary: RunSummary) -> str:
    statuses = [report.outcome.status for report in summary.tests]
    return t(
        Msg.CLI_SUMMARY,
        passed=statuses.count(Status.PASSED),
        flaky=statuses.count(Status.FLAKY),
        failed=statuses.count(Status.FAILED),
        total=len(statuses),
    )
