"""``nightplay eval``: measure NightPlay on the evaluation set (G7, ADR-0020).

For the base branch and each bug branch: a git worktree checked out detached, the
import cache and the explore checkpoints made with that branch's own code, then verify
(every scenario) and explore (the same planned runs on every branch). What the base
shows does not count on a bug branch: a scenario that also fails on the base, or the
same finding in the same explore run. The table goes to eval/results/<stamp>.md with a
JSON copy, and what changed since the previous run comes first.

With ``jobs`` above one, that many branches are measured at the same time (R0,
ADR-0021): every branch is staged at once, and the bug branches explore once the base
has. The results are the same as one at a time; only the wall-clock time changes.
"""

from __future__ import annotations

import os
import threading
from collections.abc import Callable, Mapping
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from pydantic import ValidationError
from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError

from adapters.clock_system import SystemClock
from adapters.vcs_git import GitWorktrees
from apps.cli.checkpoint import game_commit
from apps.cli.evaluation_steps import (
    BaseCheckpoints,
    Context,
    Known,
    Measured,
    Preparer,
    Staged,
    UnmeasurableError,
    explore_branch,
    stage_branch,
)
from apps.cli.godot_project import godot_preparer
from apps.cli.run import ExitCode
from apps.cli.verify import GameFactory, VerifyRun
from core.evaluation import (
    Alarm,
    BaseResult,
    BranchResult,
    Detection,
    EvalResult,
    Method,
    compare,
    describe_change,
    render,
)
from core.explore import Signature
from core.i18n import Msg, t
from core.model import Failure, FailureKind
from core.ports import ClockPort, WorkspacePort
from core.runner import TestReport
from core.schema.eval_set import EvalSet
from core.verifier import Category, Status

DEFAULT_SET = Path("eval/set.yaml")
RESULTS_FOLDER = "results"
MAX_ECHOED_CHANGES = 8
LF = "\n"  # result files keep Unix line ends on every platform (they are committed)
NIGHTPLAY_ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class EvalOptions:
    set_file: Path = DEFAULT_SET
    branches: tuple[str, ...] = ()  # a subset of the set's branches; all when empty
    runs: int | None = None
    parallel: int | None = None
    jobs: int | None = None  # branches measured at the same time


def execute_eval(
    options: EvalOptions,
    *,
    echo: Callable[[str], None],
    workspaces: WorkspacePort | None = None,
    factory: GameFactory | None = None,
    prepare: Preparer | None = None,
    clock: ClockPort | None = None,
    environ: Mapping[str, str] = os.environ,
) -> int:
    clock = clock or SystemClock()
    plan = _load_set(options.set_file, echo)
    if plan is None:
        return ExitCode.DEFINITION
    for branch in options.branches:
        if branch not in plan.branches:
            echo(t(Msg.EVAL_UNKNOWN_BRANCH, branch=branch))
            return ExitCode.DEFINITION
    branches = list(options.branches) or list(plan.branches)
    here = options.set_file.resolve().parent
    repository = here / plan.repository
    spaces = workspaces or GitWorktrees(repository, here / plan.worktrees)
    results = options.set_file.parent / RESULTS_FOLDER
    results.mkdir(parents=True, exist_ok=True)
    stamp = clock.now().astimezone().strftime("%Y%m%d-%H%M%S")
    log_path = results / f"{stamp}.log"
    runs = options.runs or plan.runs
    echo(t(Msg.EVAL_STARTING, base=plan.base, count=len(branches), runs=runs))
    jobs = options.jobs or plan.jobs
    lock = threading.Lock()  # branches measured at once share the log and the screen
    retried: list[str] = []  # the import logs set aside before a retry (ADR-0041)

    def say(line: str) -> None:
        with lock:
            echo(line)

    with (
        log_path.open("w", encoding="utf-8", newline=LF) as log_file,
        ThreadPoolExecutor(max_workers=jobs) as pool,
    ):

        def log(line: str) -> None:
            with lock:
                log_file.write(line + LF)
                log_file.flush()

        context = Context(
            plan,
            runs,
            options.parallel or plan.parallel,
            spaces,
            prepare or godot_preparer(repository, lambda log: retried.append(str(log))),
            factory,
            clock,
            environ,
            log,
            jobs,
        )
        checkpoints = BaseCheckpoints()
        # The base is submitted first, so a branch that waits for its checkpoints never
        # waits for a job that has not started.
        base_job = pool.submit(_measure_base, context, plan.base, checkpoints)
        staging = {
            branch: pool.submit(stage_branch, context, branch, checkpoints, is_base=False)
            for branch in branches
        }
        try:
            measured = base_job.result()
        except UnmeasurableError as error:
            pool.shutdown(wait=True, cancel_futures=True)
            echo(t(Msg.EVAL_BASE_FAILED, detail=str(error)))
            echo(t(Msg.EVAL_LOG, path=str(log_path)))
            return ExitCode.ENVIRONMENT
        base, known = _base_result(plan.base, measured)
        say(
            t(
                Msg.EVAL_PROGRESS_BASE,
                branch=plan.base,
                alarms=len(base.alarms),
                seconds=round(base.duration_s),
            )
        )
        jobs_by_branch = [
            pool.submit(_branch, context, branch, staging[branch], known, say)
            for branch in branches
        ]
        rows = [job.result() for job in jobs_by_branch]
    result = EvalResult(
        stamp=stamp,
        created_at=clock.now().astimezone().isoformat(timespec="seconds"),
        nightplay_commit=game_commit(NIGHTPLAY_ROOT),
        runs=runs,
        seed=measured.seed,
        base=base,
        branches=rows,
        retried_imports=retried,
    )
    previous = _previous(results, stamp)
    changes = compare(previous[1] if previous else None, result)
    (results / f"{stamp}.json").write_text(
        result.model_dump_json(indent=2) + LF, encoding="utf-8", newline=LF
    )
    table = results / f"{stamp}.md"
    text = render(result, previous[0] if previous else None, changes)
    table.write_text(text, encoding="utf-8", newline=LF)
    regressions = [change for change in changes if change.kind.is_regression]
    if regressions:
        echo(t(Msg.EVAL_REGRESSIONS, count=len(regressions)))
        for change in regressions[:MAX_ECHOED_CHANGES]:
            echo(f"  {describe_change(change)}")
    echo(
        t(
            Msg.EVAL_SUMMARY,
            total=len(rows),
            found=sum(row.found for row in rows),
            alarms=len(base.alarms),
        )
    )
    echo(t(Msg.EVAL_SAVED, path=str(table)))
    echo(t(Msg.EVAL_LOG, path=str(log_path)))
    return ExitCode.FAILED if regressions else ExitCode.OK


def _measure_base(context: Context, ref: str, checkpoints: BaseCheckpoints) -> Measured:
    staged = stage_branch(context, ref, checkpoints, is_base=True)
    return explore_branch(context, staged, Known(), is_base=True)


def _base_result(branch: str, measured: Measured) -> tuple[BaseResult, Known]:
    known = Known()
    alarms: list[Alarm] = []
    notes = list(measured.staged.notes)
    for report in _failed(measured.staged.verify):
        failure = _failure(report)
        if report.outcome.category is Category.ENVIRONMENT:
            notes.append(t(Msg.EVAL_NOTE_VERIFY_ENVIRONMENT, scenario=report.test_id))
            continue
        if _timed_out(failure):
            notes.append(t(Msg.EVAL_NOTE_VERIFY_TIMEOUT, scenario=report.test_id))
            continue
        known.scenarios.add(report.test_id)
        watcher, name = _watcher_and_name(failure)
        alarms.append(
            Alarm(method=Method.VERIFY, watcher=watcher, name=name, scenario=report.test_id)
        )
    runs: dict[Signature, list[int]] = {}
    for result in measured.explore.found:
        for signature in dict.fromkeys(Signature.of(finding) for finding in result.findings):
            runs.setdefault(signature, []).append(result.trial.index)
    for signature, indexes in runs.items():
        alarms.append(
            Alarm(
                method=Method.EXPLORE,
                watcher=signature.watcher.value,
                name=signature.name,
                scene=signature.scene,
                trials=sorted(indexes),
            )
        )
    known.runs = frozenset((i, signature) for signature, idx in runs.items() for i in idx)
    known.counts = {signature: len(indexes) for signature, indexes in runs.items()}
    base = BaseResult(
        branch=branch,
        commit=measured.staged.workspace.commit,
        duration_s=measured.duration_s,
        alarms=alarms,
        notes=notes,
    )
    return base, known


def _branch(
    context: Context,
    branch: str,
    staging: Future[Staged],
    known: Known,
    echo: Callable[[str], None],
) -> BranchResult:
    try:
        measured = explore_branch(context, staging.result(), known, is_base=False)
    except UnmeasurableError as error:
        echo(t(Msg.EVAL_PROGRESS_FAILED, branch=branch, detail=str(error)))
        return BranchResult(
            branch=branch,
            commit="",
            duration_s=0.0,
            notes=[t(Msg.EVAL_NOTE_PREPARE_FAILED, detail=str(error))],
        )
    staged = measured.staged
    detections: list[Detection] = list(staged.setup)
    notes = list(staged.notes)
    for report in _failed(staged.verify):
        if report.test_id in known.scenarios:
            notes.append(t(Msg.EVAL_NOTE_VERIFY_EXCLUDED, scenario=report.test_id))
        elif report.outcome.category is Category.ENVIRONMENT:
            notes.append(t(Msg.EVAL_NOTE_VERIFY_ENVIRONMENT, scenario=report.test_id))
        elif _timed_out(_failure(report)):
            notes.append(t(Msg.EVAL_NOTE_VERIFY_TIMEOUT, scenario=report.test_id))
        else:
            watcher, name = _watcher_and_name(_failure(report))
            detections.append(
                Detection(method=Method.VERIFY, watcher=watcher, name=name, scenario=report.test_id)
            )
    explore = measured.explore
    first = explore.first
    if first is not None:
        finding = first.findings[0]
        detections.append(
            Detection(
                method=Method.EXPLORE,
                watcher=finding.watcher.value,
                name=finding.name,
                scene=finding.scene,
                trial=first.trial.index + 1,
                runs=explore.runs,
                moves_before=len(first.trial.moves),
                moves_after=len(explore.shrunk.trial.moves) if explore.shrunk else None,
                repro=str(explore.repro) if explore.repro else None,
                on_main=known.counts.get(Signature.of(finding), 0),
            )
        )
    elif explore.code in (ExitCode.ENVIRONMENT, ExitCode.DEFINITION):
        notes.append(t(Msg.EVAL_NOTE_EXPLORE_ENVIRONMENT))
    row = BranchResult(
        branch=branch,
        commit=staged.workspace.commit,
        duration_s=measured.duration_s,
        detections=detections,
        notes=notes,
    )
    detail = t(Msg.REPORT_LIST_SEP).join(
        f"{d.method.value} {d.watcher} {d.name}" for d in detections
    )
    detail = detail or "-"
    found = t(Msg.EVAL_FOUND_YES if row.found else Msg.EVAL_FOUND_NO)
    echo(
        t(
            Msg.EVAL_PROGRESS_BRANCH,
            branch=branch,
            found=found,
            detail=detail,
            seconds=round(row.duration_s),
        )
    )
    return row


def _failed(run: VerifyRun) -> list[TestReport]:
    return [report for report in run.reports if report.outcome.status is Status.FAILED]


def _timed_out(failure: Failure | None) -> bool:
    """A scenario that ran out of its total time while the game kept answering.

    Like a setup that stops on no_response, this is a wall-clock limit: a busy machine
    trips it as well as a slow game, so it is a note, not a find (R0, ADR-0021).
    """
    return failure is not None and failure.kind is FailureKind.TOTAL_TIMEOUT


def _failure(report: TestReport) -> Failure | None:
    return report.attempts[-1].result.failure if report.attempts else None


def _watcher_and_name(failure: Failure | None) -> tuple[str, str]:
    if failure is None:
        return "unknown", "-"
    if failure.kind is FailureKind.WATCHER:
        watcher = failure.data.get("watcher")
        name = failure.data.get("name")
        if isinstance(watcher, str) and isinstance(name, str):
            return watcher, name
        return FailureKind.WATCHER.value, failure.detail[:80]
    return failure.kind.value, (failure.step_id or failure.detail[:80])


def _load_set(path: Path, echo: Callable[[str], None]) -> EvalSet | None:
    try:
        raw = YAML(typ="safe").load(path.read_text(encoding="utf-8"))
        return EvalSet.model_validate(raw)
    except (OSError, YAMLError, ValidationError) as error:
        echo(t(Msg.EVAL_BAD_SET, path=str(path), detail=str(error).splitlines()[0]))
        return None


def _previous(results: Path, stamp: str) -> tuple[str, EvalResult] | None:
    """The newest earlier result that can still be read."""
    for path in sorted(results.glob("*.json"), reverse=True):
        if path.stem >= stamp:
            continue
        try:
            return path.with_suffix(".md").name, EvalResult.model_validate_json(
                path.read_text(encoding="utf-8")
            )
        except (OSError, ValidationError):
            continue
    return None
