"""One writer's D in its place (apps/cli/diff.py): the writer, or each stage alone
(apps/cli/diff_stages.py), the gate, a second writer when the gate failed (ADR-0150), the runs
and the report; and the report when Unity could not compile the version before (ADR-0161
addenda 19 and 22). Apart from diff.py, which chooses the engine and reads the change, since
that file reached 400 lines."""

from __future__ import annotations

import shutil
from collections.abc import Callable
from pathlib import Path

from apps.cli.diff_compile import base_compile_report
from apps.cli.diff_judge import WRITERS, Change, judge_report
from apps.cli.diff_options import EXITS, DiffOptions
from apps.cli.diff_report import render, verdict
from apps.cli.diff_runs import long_path
from apps.cli.engine_layout import layout_of
from apps.cli.gate_note import retry_note
from apps.cli.run import ExitCode
from apps.cli.unity_warm import warm_keep
from apps.cli.write import WriteOptions, execute_write
from apps.cli.write_gate import execute_write_gate
from core.diffcheck.changed import diff_body
from core.diffcheck.model import DiffReport
from core.i18n import Msg, t
from core.loop.write import fill_request
from core.ports import ClockPort
from core.ports_host import ProcessSweepPort
from core.ports_loop import AgentPort, VersionError, VersionPort

TEMPLATES = Path(__file__).parent / "templates"
DIFF_REQUEST = layout_of("godot").request  # prompt-diff4, sha1 829a1a78
CHANGED_TEMPLATE = TEMPLATES / "diff-changed.md"  # the sets' neutral sentence and the diff
RETRY = -1  # _gated: the gate failed and another writer may write the tests (not an exit)


def try_diff(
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
        from apps.cli.diff_stages import current_writer, not_ready, run_stage

        if options.retry_gate and change.engine != "unity":  # Unity's alone (addendum 25)
            echo(t(Msg.DIFF_STAGE_ALONE))
            return ExitCode.DEFINITION
        kept = _kept_base_compile(change.place) if options.stage != "prepare" else None
        if kept is not None:  # prepare said it: the same answer again (ADR-0161 addendum 22)
            echo(verdict(kept, change.place / WRITERS[0]))
            echo(t(Msg.EVAL_SAVED, path=str(change.place / "report.md")))
            return EXITS.get(kept.verdict, ExitCode.OK)
        problem = not_ready(options.stage, change.place)
        if problem:
            echo(problem)
            return ExitCode.DEFINITION
        writer = current_writer(change.place)
        written = WriteOptions(change.top, change.before, writer, request, godot,
                               change.inside, options.minutes, changed=changed,
                               engine=change.engine, warm=change.warm,
                               drop_editor=options.drop_editor,
                               add_test_framework=options.add_test_framework)  # fmt: skip
        return run_stage(options, change, written, changed_text=text, versions=versions,
                         agent_for=agent_for, sweeper=sweeper, clock=clock, echo=echo,
                         gated=lambda w, last: _or_none(_gated(options, change, w, versions,
                                                               clock, echo, last=last)),
                         base_failed=lambda w: _base_failed(options, change, w, echo))  # fmt: skip
    change.place.mkdir(parents=True)
    changed.write_text(text, "utf-8", newline="\n")
    names = WRITERS if options.retry_gate else WRITERS[:1]
    try:
        for index, name in enumerate(names):
            writer = change.place / name
            echo(t(Msg.DIFF_WRITING, before=options.before, after=options.after,
                   minutes=f"{options.minutes:g}"))  # fmt: skip
            note = (retry_note(change.place / names[index - 1])
                    if index and change.engine == "unity" else "")  # addendum 25  # fmt: skip
            written = WriteOptions(change.top, change.before, writer, request, godot,
                                   change.inside, options.minutes, changed=changed,
                                   engine=change.engine, warm=change.warm, note=note,
                                   drop_editor=options.drop_editor,
                               add_test_framework=options.add_test_framework)  # fmt: skip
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


def _or_none(code: int) -> int | None:
    """None for RETRY: the stages' judge makes the second writer's place."""
    return None if code == RETRY else code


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
