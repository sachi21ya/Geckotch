"""``nightplay diff <before> <after>``: D, a preview (ADR-0142).

For one change of the person's game, an AI (claude -p, opus) reads the change and writes tests
on the version before it that print the values the change touches (the request
templates/writer-diff.md: notes r6/w4/prompt-diff4.tmpl.md, sha1 829a1a78, byte for byte). The
gate (``nightplay write-gate``'s) keeps them only when they run on the before version and touch
nothing else. They then run on both versions (apps/cli/diff_runs.py): the before version twice,
the after version once, and a second time only when the first run's judgement found something
(the funnel's plan.py). The runs are judged as observe runs are (``observe_result``): the keys
the before version's runs did not show alike are left out, and nothing is put to triage.

What the measured D was: the writer of writer_s1d.py (no Bash, 3 USD, 15 minutes, the before
version's tree imported first), changed.md as s3cprep.py made it, the gate of h2-gate.sh, and the
judging of h2-judge.sh (the base run twice). As h2-write.py did, the writer may not read the
person's repository (its tree is a copy outside it) and runs without ANTHROPIC_API_KEY.
Beside the judgement the report says which runs reported fewer tests than were written (said
on the console too), and which SCRIPT ERRORs only the after version showed
(core/diffcheck/runs.py). Everything goes to a folder of its own
(``<NightPlay's place for the repository>/diff/<when>/``): the writer's place, the tests, the
logs, report.md and report.json. The person's game folder and git history are only read.

The judge's "not found" is said as "same" only when every run reported every test function the
writer wrote and every after run ran; otherwise it is "undecided" (review rc19d J). A writer
that wrote no tests is told as that, with what it said last, and no gate runs (review A). The
repository's copies (the writer's tree, the runs' trees) are removed when it ends (review C).

Exit 0 with a report ("changed" or "same"), 1 when the gate did not pass the tests, 2 for a
project, ref or change that cannot be used, 3 when git, Godot or the writer cannot start, 4 when
the runs cannot say whether anything changed (the version before did not run its tests to the
end too: ADR-0142 addendum 3), 5 when the writer wrote no tests.

With ``twice`` (ADR-0147) two writers write apart, each try a whole D in
``<when>/try-<n>/``, and apps/cli/diff_twice.py puts their answers together
(core/diffcheck/twice.py: a change when either told one) in ``<when>/report.md``, with the try
that told it.

With ``retry_gate`` (ADR-0150) tests the gate did not pass are written once more by a
second writer in ``<when>/writer-2/``, with the same time limit and budget, and its tests are
the ones gated and run; tests the gate passed are used as they are, and a writer that wrote none
is not asked again.

The judging (the runs on both versions and the report) is apps/cli/diff_judge.py, the look at
both versions' project.godot apps/cli/diff_project.py (this file had passed 400
lines).
"""

from __future__ import annotations

import shutil
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from enum import IntEnum
from functools import partial
from pathlib import Path

from apps.cli.diff_compile import base_compile_report
from apps.cli.diff_judge import WRITERS, Change, judge_report
from apps.cli.diff_judge import writer_record as writer_record  # where it was
from apps.cli.diff_project import without_project
from apps.cli.diff_report import render, verdict
from apps.cli.diff_runs import long_path
from apps.cli.engine_layout import layout_of
from apps.cli.godot_project import ProjectError, load_godot_project, project_folder
from apps.cli.run import ExitCode
from apps.cli.twin_quick import default_place
from apps.cli.unity_warm import warm_home, warm_keep
from apps.cli.write import WriteOptions, execute_write
from apps.cli.write_gate import execute_write_gate
from core.diffcheck.changed import diff_body
from core.diffcheck.model import DiffReport, Verdict
from core.i18n import Msg, t
from core.loop.write import fill_request
from core.ports import ClockPort
from core.ports_host import ProcessSweepPort
from core.ports_loop import AgentPort, ChangeTextPort, VersionError, VersionPort
from core.schema import DefinitionError

TEMPLATES = Path(__file__).parent / "templates"
DIFF_REQUEST = layout_of("godot").request  # prompt-diff4, sha1 829a1a78
CHANGED_TEMPLATE = TEMPLATES / "diff-changed.md"  # the sets' neutral sentence and the diff
FOLDER = "diff"
WRITER_MINUTES = 15.0  # what the request tells the writer, and its time limit (h2-write.py)


RETRY = -1  # _gated: the gate failed and another writer may write the tests (not an exit)


class DiffExit(IntEnum):
    """D's own exit codes beside ExitCode's 0-3."""

    UNDECIDED = 4  # the runs cannot say whether anything changed
    NO_TESTS = 5  # the writer wrote no tests (not signed in, an error, or nothing)


EXITS: dict[Verdict, int] = {"gate_failed": ExitCode.FAILED, "no_tests": DiffExit.NO_TESTS,
                             "undecided": DiffExit.UNDECIDED,
                             "base_did_not_run": DiffExit.UNDECIDED}  # fmt: skip


@dataclass(frozen=True)
class DiffOptions:
    project: Path  # the folder with nightplay/nightplay.yaml
    before: str = "HEAD~1"
    after: str = "HEAD"
    work: Path | None = None
    minutes: float = WRITER_MINUTES
    twice: bool = False  # two writers apart, told when either tells (ADR-0147)
    retry_gate: bool = False  # a second writer when the gate fails (ADR-0150)
    # one stage alone, in ``place``: prepare, write or judge (ADR-0157); "all": one go
    stage: str = "all"
    place: Path | None = None


def execute_diff(
    options: DiffOptions,
    *,
    echo: Callable[[str], None],
    environ: Mapping[str, str],
    versions_for: Callable[[Path], VersionPort],  # Godot's executable -> its versions
    changes: ChangeTextPort,
    # (the writer's place, the person's repository it may not read) -> its writer
    agent_for: Callable[[Path, Path], AgentPort],
    sweeper: ProcessSweepPort,
    clock: ClockPort,
    now: Callable[[], str] = lambda: f"{datetime.now():%Y%m%d-%H%M%S}",
    # a Unity game's (Unity.exe, its test platform) -> its versions (ADR-0161 addendum 1)
    unity_versions_for: Callable[[Path, str], VersionPort] | None = None,
) -> int:
    from apps.cli.diff_stages import refusal

    refused = refusal(options)
    if refused:
        echo(refused)
        return ExitCode.DEFINITION
    engine = _engine(options, environ, echo, versions_for, unity_versions_for)
    if isinstance(engine, int):
        return engine
    name, game, executable, make_versions = engine
    found = _change(options, game, changes, environ, echo, now)
    if isinstance(found, int):
        return found
    change, diff = replace(found[0], engine=name), found[1]
    if name == "unity":  # one Library kept per game between D runs (ADR-0161 addendum 10)
        root = options.work or default_place(change.top, environ)
        change = replace(change, warm=warm_home(root, change.top, change.inside))
    versions = make_versions()
    missing = without_project(options, change, versions, echo)
    if missing is not None:
        return missing
    run = partial(_try, options, executable, diff=diff, versions=versions,
                  agent_for=agent_for, sweeper=sweeper, clock=clock, echo=echo)  # fmt: skip
    if not options.twice:
        return run(change)
    from apps.cli.diff_twice import run_twice

    return run_twice(change.place, lambda place: run(replace(change, place=place)), echo=echo)


def _engine(
    options: DiffOptions,
    environ: Mapping[str, str],
    echo: Callable[[str], None],
    versions_for: Callable[[Path], VersionPort],
    unity_versions_for: Callable[[Path, str], VersionPort] | None,
) -> tuple[str, Path, Path, Callable[[], VersionPort]] | int:
    """The game's engine, its folder, its executable and how to make its versions; or the exit
    code when its settings cannot be used. Godot's as before; Unity's (ADR-0161 addendum 1)
    when the settings say unity, or a Unity project has no Godot project beside it."""
    from apps.cli.unity_project import (
        engine_of,
        find_unity_project,
        framework_line,
        load_unity_project,
        unity_fix,
    )

    folder = project_folder(options.project)  # game/ below the top is found, as init does
    if engine_of(folder) != "unity":
        try:
            project = load_godot_project(folder, environ)
        except (ProjectError, DefinitionError) as error:
            echo(str(error))
            return ExitCode.DEFINITION
        godot = project.executable
        return "godot", project.game, godot, lambda: versions_for(godot)
    game = find_unity_project(folder)
    try:
        if game is None:
            raise ProjectError(t(Msg.UNITY_NO_PROJECT, path=str(folder)))
        unity = load_unity_project(game, environ)
    except (ProjectError, DefinitionError) as error:
        echo(str(error))
        return ExitCode.DEFINITION
    if not unity.executable.is_file() or unity_versions_for is None:
        echo(t(Msg.UNITY_MISSING, version=unity.version, path=str(unity.executable)))
        echo(unity_fix(unity.version, environ))
        return ExitCode.DEFINITION
    framework = framework_line(unity.game)  # the writer's tests cannot compile without it
    if framework.mark != "ok":
        echo(f"{framework.seen}\n{framework.fix}")
        return ExitCode.DEFINITION
    made = unity_versions_for
    return "unity", unity.game, unity.executable, lambda: made(unity.executable, unity.platform)


def _try(
    options: DiffOptions,
    godot: Path,
    change: Change,
    *,
    diff: str,
    versions: VersionPort,
    agent_for: Callable[[Path, Path], AgentPort],
    sweeper: ProcessSweepPort,
    clock: ClockPort,
    echo: Callable[[str], None],
) -> int:
    """One writer, its gate, the runs and the report, in ``change.place``; with retry_gate a
    second writer when the gate did not pass the first one's tests."""
    changed = change.place / "changed.md"
    # Godot's request as D was measured with it; Unity's its own (ADR-0161 addendum 1)
    request = DIFF_REQUEST if change.engine != "unity" else layout_of(change.engine).request
    template = CHANGED_TEMPLATE.read_text(encoding="utf-8")
    text = fill_request(template, {"DIFF": diff_body(diff)})
    if options.stage != "all":  # one stage alone (ADR-0157)
        from apps.cli.diff_stages import not_ready, run_stage

        kept = _kept_base_compile(change.place) if options.stage != "prepare" else None
        if kept is not None:  # prepare said it: the same answer again (ADR-0161 addendum 22)
            echo(verdict(kept, change.place / WRITERS[0]))
            echo(t(Msg.EVAL_SAVED, path=str(change.place / "report.md")))
            return EXITS.get(kept.verdict, ExitCode.OK)
        problem = not_ready(options.stage, change.place)
        if problem:
            echo(problem)
            return ExitCode.DEFINITION
        writer = change.place / WRITERS[0]
        written = WriteOptions(change.top, change.before, writer, request, godot,
                               change.inside, options.minutes, changed=changed,
                               engine=change.engine, warm=change.warm)  # fmt: skip
        return run_stage(options, change, written, changed_text=text, versions=versions,
                         agent_for=agent_for, sweeper=sweeper, clock=clock, echo=echo,
                         gated=lambda w: _gated(options, change, w, versions, clock, echo,
                                                last=True),
                         base_failed=lambda w: _base_failed(options, change, w, echo))  # fmt: skip
    change.place.mkdir(parents=True)
    changed.write_text(text, "utf-8", newline="\n")
    names = WRITERS if options.retry_gate else WRITERS[:1]
    try:
        for index, name in enumerate(names):
            writer = change.place / name
            echo(t(Msg.DIFF_WRITING, before=options.before, after=options.after,
                   minutes=f"{options.minutes:g}"))  # fmt: skip
            written = WriteOptions(change.top, change.before, writer, request, godot,
                                   change.inside, options.minutes, changed=changed,
                                   engine=change.engine, warm=change.warm)  # fmt: skip
            code = execute_write(written, versions=versions, agent=agent_for(writer, change.top),
                                 sweeper=sweeper, clock=clock, echo=echo)  # fmt: skip
            if code != ExitCode.OK:  # a version before Unity cannot compile: said (addendum 19)
                said = _base_failed(options, change, writer, echo)
                return code if said is None else said
            last = index == len(names) - 1
            code = _gated(options, change, writer, versions, clock, echo, last=last)
            if code != RETRY:
                return code
            echo(t(Msg.DIFF_GATE_RETRY, path=str(writer / "gate.json")))
        raise AssertionError("the last writer is never retried")
    finally:  # the copies of the repository, with its committed secrets (review C)
        warm_keep(versions, change.warm)  # Unity: the last Library for the next D
        for copy in (*(change.place / name / "tree" for name in names), change.place / "work"):
            shutil.rmtree(long_path(copy), ignore_errors=True)


def _gated(
    options: DiffOptions,
    change: Change,
    writer: Path,
    versions: VersionPort,
    clock: ClockPort,
    echo: Callable[[str], None],
    *,
    last: bool,
) -> int:
    """The writer's tests gated, run and judged; RETRY, before anything else, when the gate did
    not pass them and another writer may write them (not ``last``)."""
    layout = layout_of(change.engine)
    source = writer / "tree" / change.inside / layout.tests
    wrote = source.is_dir() and bool(layout.written(source))
    passed = False
    if wrote:
        gate = execute_write_gate(writer, versions=versions, clock=clock, echo=echo)
        if gate not in (ExitCode.OK, ExitCode.FAILED):
            return gate
        passed = gate == ExitCode.OK
        if not passed and not last:
            return RETRY
    tests = change.place / "tests"
    try:
        if wrote:
            shutil.copytree(long_path(source), long_path(tests))
        report = judge_report(options, change, writer, tests, versions, echo, wrote=wrote,
                              passed=passed)  # fmt: skip
    except (VersionError, OSError) as error:  # OSError: a tree's copy failed (disk, long paths)
        echo(t(Msg.WRITE_CANNOT_RUN, detail=str(error)))
        return ExitCode.ENVIRONMENT
    return _reported(report, change, writer, echo)


def _base_failed(
    options: DiffOptions, change: Change, writer: Path, echo: Callable[[str], None]
) -> int | None:
    """When the writer's import of the version before said C# errors, the report saying so
    written and its exit code; None otherwise (ADR-0161 addenda 19 and 22)."""
    report = base_compile_report(options.before, options.after, change, writer)
    return None if report is None else _reported(report, change, writer, echo)


def _kept_base_compile(place: Path) -> DiffReport | None:
    """The report a prepare stage wrote when the version before did not compile; None when
    there is none (ADR-0161 addendum 22)."""
    try:
        report = DiffReport.model_validate_json((place / "report.json").read_text("utf-8"))
    except (OSError, ValueError):
        return None
    return report if report.base_compile is not None else None


def _reported(report: DiffReport, change: Change, writer: Path, echo: Callable[[str], None]) -> int:
    """The report written beside its table, its verdict said: the exit code."""
    table = change.place / "report.md"
    table.write_text(render(report, writer), encoding="utf-8", newline="\n")
    (change.place / "report.json").write_text(
        report.model_dump_json(indent=1), encoding="utf-8", newline="\n"
    )
    echo(verdict(report, writer))
    for short in report.short_runs:  # said here too (audit rc19d)
        echo(t(Msg.DIFF_SHORT_RUN, run=short.run, defined=short.defined, reported=short.reported))
    echo(t(Msg.EVAL_SAVED, path=str(table)))
    return EXITS.get(report.verdict, ExitCode.OK)


def _change(
    options: DiffOptions,
    game: Path,
    changes: ChangeTextPort,
    environ: Mapping[str, str],
    echo: Callable[[str], None],
    now: Callable[[], str],
) -> tuple[Change, str] | int:
    """The two commits and the diff between them, or the exit code when they cannot be used."""
    try:
        top = changes.toplevel(game)
    except VersionError:
        echo(t(Msg.TWIN_QUICK_NOT_GIT, path=str(game)))
        return ExitCode.DEFINITION
    commits = []
    for ref in (options.before, options.after):
        try:
            commits.append(changes.resolve(top, ref))
        except VersionError as error:
            echo(t(Msg.DIFF_BAD_REF, ref=ref, detail=str(error)))
            return ExitCode.DEFINITION
    try:
        diff = changes.diff_text(top, commits[0], commits[1])
    except VersionError as error:
        echo(t(Msg.WRITE_CANNOT_RUN, detail=str(error)))
        return ExitCode.ENVIRONMENT
    if not diff.strip():
        echo(t(Msg.DIFF_NO_CHANGE, before=options.before, after=options.after))
        return ExitCode.DEFINITION
    try:  # git's top and Python's path may differ: subst drives, junctions (review D)
        inside = game.resolve().relative_to(top.resolve()).as_posix()
    except ValueError:
        echo(t(Msg.DIFF_GAME_OUTSIDE, game=str(game.resolve()), top=str(top.resolve())))
        return ExitCode.DEFINITION
    given = options.place.resolve() if options.place is not None else None
    place = given or (options.work or default_place(top, environ)).resolve() / FOLDER / now()
    if place.is_relative_to(top.resolve()):  # the writer may read nothing of the repository
        echo(t(Msg.DIFF_PLACE_INSIDE, path=str(top.resolve())))
        return ExitCode.DEFINITION
    named, number = place, 1
    while given is None and named.exists():  # two runs started in one second (review L)
        number += 1
        named = place.with_name(f"{place.name}-{number}")
    return Change(top, commits[0], commits[1], inside, named), diff
