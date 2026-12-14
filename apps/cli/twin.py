"""``nightplay twin``: run the base and each branch with the same plan and compare (ADR-0022).

The base is run twice (three times with the self-check): what its own passes disagree
on is noise and is masked. Each branch is run once and judged against the base, run by
run: where the two first differ, on which keys, and whether what happened is different
or only when and how much. No invariant and no scenario's expectation is used for the
judgement. The table goes to <the set's folder>/twin/<stamp>.md with a JSON copy.

A different outcome is not yet a bug. Each branch's diff is read for what it says it
does (ADR-0025): a text put in a text's place, a number tuned. Differences that are only
that are reported as an intended change; what nothing explains is a suspected bug.
"""

from __future__ import annotations

import os
import threading
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from pathlib import Path

from pydantic import ValidationError
from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError

from adapters.clock_system import SystemClock
from adapters.tests_gut import GutTests
from adapters.vcs_git import GitWorktrees
from apps.cli.checkpoint import game_commit
from apps.cli.godot_project import godot_preparer
from apps.cli.run import ExitCode
from apps.cli.twin_control import ControlSetup, read_declared, read_files, run_control
from apps.cli.twin_replay import replay_hits
from apps.cli.twin_settle import BranchView, confirmed, counted
from apps.cli.twin_steps import (
    EXPLORE,
    Pass,
    PassContext,
    Preparer,
    UnmeasurableError,
    boot_known,
    checkout,
    observe,
)
from apps.cli.verify import GameFactory
from core.explore import Signature
from core.i18n import Msg, t
from core.ports import ChangesPort, ClockPort, GameTestsPort, WorkspacePort
from core.scenario import describe
from core.schema.eval_set import EvalSet
from core.twin import (
    BranchTwin,
    Segment,
    Trace,
    TwinResult,
    Unit,
    Verdict,
    control_edits,
    count_keys,
    dump_result,
    judge,
    learn_noise,
    reach,
    render_result,
    shape_label,
    unsteady_runs,
    verdict_label,
)
from core.twin.table import findings_line

DEFAULT_SET = Path("eval/set.yaml")
RESULTS_FOLDER = "twin"
LF = "\n"  # result files keep Unix line ends on every platform (they are committed)
NIGHTPLAY_ROOT = Path(__file__).resolve().parents[2]
VERSION = "VERSION"  # the commit a handed-out zip was made from (ADR-0069)
_SHOWN_TESTS = 5
GENERIC_KINDS = ("error", "missing", "crash", "stall")


@dataclass(frozen=True)
class TwinOptions:
    set_file: Path = DEFAULT_SET
    branches: tuple[str, ...] = ()  # a subset of the set's branches; all when empty
    runs: int | None = None
    parallel: int | None = None
    jobs: int | None = None  # branches measured at the same time
    tests: bool = True  # run the game's own tests, observed
    check: bool = True  # a third pass of the base, which must show nothing
    explain: bool = True  # read each branch's diff for what it says it does (ADR-0025)
    confirm: bool = True  # run the runs that differ strongly once more (ADR-0028)
    reruns: int = 0  # then the suspect findings' runs N times more, counted per value (ADR-0119)
    geckotch: bool = False  # the Geckotch check's words: "changed", not "bug" (ADR-0065)


def nightplay_commit(root: Path = NIGHTPLAY_ROOT) -> str:
    """NightPlay's own commit: from git, or from the VERSION file of an unzipped copy."""
    if commit := game_commit(root):
        return commit
    shipped = root / VERSION
    return shipped.read_text(encoding="utf-8").strip() if shipped.is_file() else ""


def execute_twin(
    options: TwinOptions,
    *,
    echo: Callable[[str], None],
    workspaces: WorkspacePort | None = None,
    factory: GameFactory | None = None,
    prepare: Preparer | None = None,
    tests: GameTestsPort | None = None,
    changes: ChangesPort | None = None,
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
    reader = changes if changes is not None else _reader(spaces)
    if not options.explain:
        reader = None
    retried: list[str] = []  # the import logs set aside before a retry (ADR-0041)
    prepare = prepare or godot_preparer(repository, lambda log: retried.append(str(log)))
    results = options.set_file.parent / RESULTS_FOLDER
    results.mkdir(parents=True, exist_ok=True)
    stamp = clock.now().astimezone().strftime("%Y%m%d-%H%M%S")
    runs = options.runs or plan.runs
    jobs = options.jobs or plan.jobs
    lock = threading.Lock()  # branches measured at once share the log and the screen

    with (results / f"{stamp}.log").open("w", encoding="utf-8", newline=LF) as log_file:

        def log(line: str) -> None:
            with lock:
                log_file.write(line + LF)
                log_file.flush()

        def say(line: str) -> None:
            with lock:
                echo(line)

        context = PassContext(
            plan=plan,
            runs=runs,
            parallel=options.parallel or plan.parallel,
            clock=clock,
            environ=environ,
            log=log,
            factory=factory,
            scenarios=here / plan.scenarios if plan.scenarios else None,
        )
        say(t(Msg.TWIN_STARTING, base=plan.base, count=len(branches), runs=runs))
        try:
            workspace, project = checkout(spaces, prepare, plan.base, environ)
        except UnmeasurableError as error:
            say(t(Msg.EVAL_BASE_FAILED, detail=str(error)))
            return ExitCode.ENVIRONMENT
        if options.tests:
            # As many test processes per version as games: the machine's share is the same.
            explore = project.settings.explore
            at_once = context.parallel or explore.parallel
            own = GutTests(project.executable, parallel=at_once, environ=environ)
            context = replace(context, tests=tests or own)

        # What the base shows as it boots, untouched, stops no run of any version (ADR-0043).
        booted = boot_known(context, project)
        context = replace(context, boot_known=frozenset(Signature.of(f) for f in booted))
        boot_notes = tuple(t(Msg.TWIN_NOTE_BOOT, detail=describe(finding)) for finding in booted)
        # The base: the passes after the first run at the same time when branches may
        # (they are passes of the same checkout, each with its own run folders).
        t0 = clock.monotonic()
        first = observe(context, project, workspace.path)
        say(t(Msg.TWIN_PROGRESS_BASE, branch=plan.base, passes=1, seconds=_since(clock, t0)))
        context = replace(context, checkpoints=False)
        more = 2 if options.check else 1
        with ThreadPoolExecutor(max_workers=min(more, jobs)) as pool:
            later = list(pool.map(lambda _: observe(context, project, workspace.path), range(more)))
        say(t(Msg.TWIN_PROGRESS_BASE, branch=plan.base, passes=1 + more, seconds=_since(clock, t0)))
        second = later[0]
        mask = learn_noise(first.units, second.units)
        reference = _reference(first.units, second.units)
        self_check: BranchTwin | None = None
        if options.check:
            # A pass may lose a run to the machine: nothing to compare there.
            again = {run: unit for run, unit in reference.items() if run in later[1].units}
            self_check = judge(
                plan.base,
                workspace.commit,
                again,
                later[1].units,
                mask,
                duration_s=clock.monotonic() - t0,
            )
        # What the base does not repeat by itself is not judged in a branch.
        shaky = unsteady_runs(mask, self_check)
        reference = {run: unit for run, unit in reference.items() if run not in shaky}
        context = replace(context, base_project=project, checkpoints=True)
        # Runs in which any pass of the base already had a watcher's finding.
        base_watched = set(first.watchers).union(*(done.watchers for done in later))
        setup = ControlSetup(spaces, prepare, plan.base, reference, mask, clock, environ)

        def measure(branch: str) -> BranchTwin:
            started = clock.monotonic()
            branch_log = _prefixed(log, branch) if jobs > 1 else log
            own = replace(context, log=branch_log)
            try:
                space, branch_project = checkout(spaces, prepare, branch, environ)
            except UnmeasurableError as error:
                say(t(Msg.EVAL_PROGRESS_FAILED, branch=branch, detail=str(error)))
                note = t(Msg.EVAL_NOTE_PREPARE_FAILED, detail=str(error))
                return BranchTwin(branch, "", 0, (), (), notes=(note,))
            done = observe(own, branch_project, space.path)
            notes = list(_notes(done, first))
            files = read_files(reader, plan.base, branch, notes)
            change = read_declared(files)
            row = judge(
                branch,
                space.commit,
                reference,
                done.units,
                mask,
                notes=tuple(notes),
                texts=change.texts if change is not None else (),
                changed=frozenset(f.path for f in files or ()),
            )
            watched = _generic_watchers(done, base_watched)
            row = replace(
                row,
                watchers=tuple(watched.values()),
                change=change.kind.value if change is not None else "",
                tuned=change.tuned if change is not None else (),
            )
            # The checkpoints are not made again: only what explore found can show again.
            shown = [run for run in watched if run.startswith(EXPLORE)]
            view = BranchView(branch, space.commit, own, branch_project, space.path, reference,
                              mask, change.texts if change is not None else (),
                              frozenset(f.path for f in files or ()))  # fmt: skip
            row = confirmed(row, view, watched, shown, on=options.confirm, clock=clock)
            # Which changed functions the play passed: a replay with marks (ADR-0056).
            row = replace(row, hits=replay_hits(own, branch_project, space.path, files, done, mask))
            edits = control_edits(change) if change is not None else ()
            if edits and row.unexplained:
                row = run_control(row, edits, setup, own)
            row = counted(row, view, options.reruns)
            row = replace(row, duration_s=clock.monotonic() - started)
            say(
                t(
                    Msg.TWIN_PROGRESS_BRANCH,
                    branch=branch,
                    verdict=verdict_label(row.verdict, geckotch=options.geckotch),
                    shape=shape_label(row.shape),
                    differing=len(row.findings),
                    compared=row.compared,
                    seconds=round(row.duration_s),
                )
            )
            return row

        with ThreadPoolExecutor(max_workers=jobs) as pool:
            rows = list(pool.map(measure, branches))

    result = TwinResult(
        stamp=stamp,
        nightplay_commit=nightplay_commit(),
        base=plan.base,
        base_commit=workspace.commit,
        runs=runs,
        noise=mask,
        self_check=self_check,
        branches=tuple(rows),
        notes=(*boot_notes, *first.notes),
        unsteady=tuple(sorted(shaky)),
        keys=count_keys(first.units, mask, shaky),
        retried_imports=tuple(retried),
        # The game's own tests are segments; only the runs NightPlay played went somewhere.
        reach=reach(
            {run: unit for run, unit in first.units.items() if isinstance(unit, Trace)},
            mask,
            {run: detail for run, (_, detail) in first.watchers.items()},
        ),
    )
    table = results / f"{stamp}.md"
    table.write_text(render_result(result, geckotch=options.geckotch), encoding="utf-8", newline=LF)
    (results / f"{stamp}.json").write_text(dump_result(result), encoding="utf-8", newline=LF)
    found = sum(row.found for row in rows)
    echo(t(Msg.TWIN_SUMMARY, total=len(rows), found=found))
    echo(
        t(
            Msg.GECKOTCH_SUMMARY_VERDICT if options.geckotch else Msg.TWIN_SUMMARY_VERDICT,
            total=len(rows),
            suspect=sum(row.verdict is Verdict.SUSPECT for row in rows),
            no_tests=sum(row.suspect_without_tests for row in rows),
            intended=sum(row.verdict is Verdict.INTENDED for row in rows),
            tuning=sum(row.verdict is Verdict.TUNING for row in rows),
        )
    )
    if result.reach is not None and result.reach.idle:
        echo(t(Msg.TWIN_REACH_STUCK, scene=result.reach.scenes[0][0], spread=result.reach.spread))
        if result.reach.findings:
            echo(findings_line(result.reach))
    echo(t(Msg.EVAL_SAVED, path=str(table)))
    return ExitCode.OK


def _reader(spaces: WorkspacePort) -> ChangesPort | None:
    """The checkouts' own way to tell what a branch changed, when they have one."""
    return spaces if isinstance(spaces, GitWorktrees) else None


def _reference(first: Mapping[str, Unit], second: Mapping[str, Unit]) -> dict[str, Unit]:
    """The base's runs to compare with: of its two passes, the one that got further.

    A pass may lose a run to the machine (a game that did not answer in time).
    """
    out: dict[str, Unit] = dict(second)
    for run, unit in first.items():
        other = out.get(run)
        if other is None or _reach(unit) >= _reach(other):
            out[run] = unit
    return out


def _reach(unit: Unit) -> int:
    return unit.trace.end if isinstance(unit, Segment) else unit.end


def _notes(done: Pass, base: Pass) -> tuple[str, ...]:
    """What the usual watchers and the game's own tests showed that the base did not."""
    notes = list(done.notes)
    for run, (_, detail) in sorted(done.watchers.items()):
        if run not in base.watchers:
            notes.append(
                t(Msg.TWIN_NOTE_WATCHER, detail=t(Msg.REPORT_LABELLED, label=run, text=detail))
            )
    failed = [name for name in done.failed_tests if name not in base.failed_tests]
    if failed:
        shown = ", ".join(failed[:_SHOWN_TESTS])
        notes.append(t(Msg.TWIN_NOTE_TESTS_FAILED, count=len(failed), tests=shown))
    return tuple(notes)


def _generic_watchers(done: Pass, base_watched: set[str]) -> dict[str, str]:
    """Findings of the watchers nobody writes for a game, in runs the base was clean in.

    By run, as they are reported: the run, then what the watcher showed. An error, a
    missing node or file, a crash, a game that did not answer in time: what a busy
    machine trips too is sorted out by running the run again (``_seen_again``).
    """
    new = {run: found for run, found in done.watchers.items() if run not in base_watched}
    found = {
        run: (kind, t(Msg.REPORT_LABELLED, label=run, text=text))
        for run, (kind, text) in sorted(new.items())
    }
    return {run: text for run, (kind, text) in found.items() if kind in GENERIC_KINDS}


def _prefixed(log: Callable[[str], None], branch: str) -> Callable[[str], None]:
    return lambda line: log(f"[{branch}] {line}")


def _since(clock: ClockPort, t0: float) -> int:
    return round(clock.monotonic() - t0)


def _load_set(path: Path, echo: Callable[[str], None]) -> EvalSet | None:
    try:
        data = YAML(typ="safe").load(path.read_text(encoding="utf-8"))
        return EvalSet.model_validate(data)
    except (OSError, YAMLError, ValidationError) as error:
        echo(t(Msg.EVAL_BAD_SET, path=str(path), detail=str(error).splitlines()[0]))
        return None
