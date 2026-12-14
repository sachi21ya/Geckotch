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
end too: plan 3798, ADR-0142 addendum 3), 5 when the writer wrote no tests.
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import IntEnum
from pathlib import Path

from apps.cli.diff_report import render, verdict
from apps.cli.diff_runs import BEFORE_RUNS, Version, long_path, prepare, run
from apps.cli.godot_project import ProjectError, load_godot_project
from apps.cli.observe import ObserveOptions, observe_result, read_run
from apps.cli.observe_unsteady import add_wavering
from apps.cli.run import ExitCode
from apps.cli.twin_quick import default_place
from apps.cli.write import OBSERVER, REPORT, TESTS, WriteOptions, execute_write
from apps.cli.write_gate import execute_write_gate
from core.diffcheck.changed import diff_body
from core.diffcheck.model import (
    DiffReport,
    LostRunModel,
    NewErrorModel,
    ShortRunModel,
    Undecided,
    Verdict,
    WriterResult,
    writer_result,
)
from core.diffcheck.runs import defined_tests, new_script_errors, short_runs
from core.i18n import Msg, t
from core.loop.write import fill_request
from core.ports import ClockPort
from core.ports_host import ProcessSweepPort
from core.ports_loop import AgentPort, ChangeTextPort, VersionError, VersionPort
from core.schema import DefinitionError

TEMPLATES = Path(__file__).parent / "templates"
DIFF_REQUEST = TEMPLATES / "writer-diff.md"  # prompt-diff4, sha1 829a1a78 (plan 3665)
CHANGED_TEMPLATE = TEMPLATES / "diff-changed.md"  # the sets' neutral sentence and the diff
FOLDER = "diff"
WRITER_MINUTES = 15.0  # what the request tells the writer, and its time limit (h2-write.py)
AFTER_RUNS = 2  # the second only when the first found something (plan.py)
SAID = 200  # characters of what the writer said last, kept in the report


class DiffExit(IntEnum):
    """D's own exit codes beside ExitCode's 0-3."""

    UNDECIDED = 4  # the runs cannot say whether anything changed
    NO_TESTS = 5  # the writer wrote no tests (not signed in, an error, or nothing)


@dataclass(frozen=True)
class DiffOptions:
    project: Path  # the folder with nightplay/nightplay.yaml
    before: str = "HEAD~1"
    after: str = "HEAD"
    work: Path | None = None
    minutes: float = WRITER_MINUTES


@dataclass(frozen=True)
class _Change:
    top: Path
    before: str  # commits
    after: str
    inside: str  # the project's folder in the repository ("." at the top)
    place: Path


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
) -> int:
    try:
        project = load_godot_project(options.project.resolve(), environ)
    except (ProjectError, DefinitionError) as error:
        echo(str(error))
        return ExitCode.DEFINITION
    found = _change(options, project.game, changes, environ, echo, now)
    if isinstance(found, int):
        return found
    change, diff = found
    versions = versions_for(project.executable)
    change.place.mkdir(parents=True)
    changed = change.place / "changed.md"
    template = CHANGED_TEMPLATE.read_text(encoding="utf-8")
    changed.write_text(fill_request(template, {"DIFF": diff_body(diff)}), "utf-8", newline="\n")
    writer = change.place / "writer"
    echo(t(Msg.DIFF_WRITING, before=options.before, after=options.after,
           minutes=f"{options.minutes:g}"))  # fmt: skip
    written = WriteOptions(change.top, change.before, writer, DIFF_REQUEST, project.executable,
                           change.inside, options.minutes, changed=changed)  # fmt: skip
    try:
        code = execute_write(written, versions=versions, agent=agent_for(writer, change.top),
                             sweeper=sweeper, clock=clock, echo=echo)  # fmt: skip
        if code != ExitCode.OK:
            return code
        return _gated(options, change, versions, clock, echo)
    finally:  # the copies of the repository, with its committed secrets (review C)
        for copy in (writer / "tree", change.place / "work"):
            shutil.rmtree(long_path(copy), ignore_errors=True)


def _gated(
    options: DiffOptions,
    change: _Change,
    versions: VersionPort,
    clock: ClockPort,
    echo: Callable[[str], None],
) -> int:
    writer = change.place / "writer"
    source = writer / "tree" / change.inside / TESTS
    wrote = source.is_dir() and any(p.name != OBSERVER.name for p in source.glob("*.gd"))
    passed = False
    if wrote:
        gate = execute_write_gate(writer, versions=versions, clock=clock, echo=echo)
        if gate not in (ExitCode.OK, ExitCode.FAILED):
            return gate
        passed = gate == ExitCode.OK
    tests = change.place / "tests"
    try:
        if wrote:
            shutil.copytree(long_path(source), long_path(tests))
        report = _report(options, change, tests, versions, echo, wrote=wrote, passed=passed)
    except (VersionError, OSError) as error:  # OSError: a tree's copy failed (disk, long paths)
        echo(t(Msg.WRITE_CANNOT_RUN, detail=str(error)))
        return ExitCode.ENVIRONMENT
    table = change.place / "report.md"
    table.write_text(render(report, writer), encoding="utf-8", newline="\n")
    (change.place / "report.json").write_text(
        report.model_dump_json(indent=1), encoding="utf-8", newline="\n"
    )
    echo(verdict(report, writer))
    for short in report.short_runs:  # said here too (audit rc19d)
        echo(t(Msg.DIFF_SHORT_RUN, run=short.run, defined=short.defined, reported=short.reported))
    echo(t(Msg.EVAL_SAVED, path=str(table)))
    codes: dict[Verdict, int] = {"gate_failed": ExitCode.FAILED, "no_tests": DiffExit.NO_TESTS,
                                 "undecided": DiffExit.UNDECIDED,
                                 "base_did_not_run": DiffExit.UNDECIDED}  # fmt: skip
    return codes.get(report.verdict, ExitCode.OK)


def _change(
    options: DiffOptions,
    game: Path,
    changes: ChangeTextPort,
    environ: Mapping[str, str],
    echo: Callable[[str], None],
    now: Callable[[], str],
) -> tuple[_Change, str] | int:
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
    place = (options.work or default_place(top, environ)).resolve() / FOLDER / now()
    if place.is_relative_to(top.resolve()):  # the writer may read nothing of the repository
        echo(t(Msg.DIFF_PLACE_INSIDE, path=str(top.resolve())))
        return ExitCode.DEFINITION
    named, number = place, 1
    while named.exists():  # two runs started in one second (review L)
        number += 1
        named = place.with_name(f"{place.name}-{number}")
    return _Change(top, commits[0], commits[1], inside, named), diff


def writer_record(writer: Path) -> dict[str, object]:
    """The writer's write.json, or nothing when it is missing or cut short (review B)."""
    try:
        data = json.loads((writer / REPORT).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _writer_error(result: WriterResult | None) -> str | None:
    """What a writer that ended in an error said last (review M), or how it ended."""
    if result is None or not result.is_error:
        return None
    return result.message.strip()[:SAID] or result.subtype or "error"


def _report(
    options: DiffOptions,
    change: _Change,
    tests: Path,
    versions: VersionPort,
    echo: Callable[[str], None],
    *,
    wrote: bool,
    passed: bool,
) -> DiffReport:
    writer = change.place / "writer"
    files = {p.name: p.read_text("utf-8", "replace") for p in sorted(tests.glob("*.gd"))}
    transcript = writer / "write.jsonl"
    lines = transcript.read_text("utf-8", "replace").splitlines() if transcript.is_file() else []
    result = writer_result(lines)
    record = writer_record(writer)
    seconds = record.get("seconds", 0.0)
    defined = len(defined_tests(files))
    base: dict[str, object] = {
        "before": options.before,
        "after": options.after,
        "before_commit": change.before,
        "after_commit": change.after,
        "files": [name for name in files if name != OBSERVER.name],
        "defined": defined,
        "cost_usd": result.cost_usd if result else None,
        "writer_minutes": round(float(seconds) / 60, 1) if isinstance(seconds, int | float) else 0,
        "writer_timed_out": record.get("timed_out") is True,
        "writer_error": _writer_error(result),
    }
    if not passed:
        return DiffReport.model_validate(
            {
                **base,
                "verdict": "gate_failed" if wrote else "no_tests",
                "judge": None,
                "after_runs": 0,
                "short_runs": [],
                "new_errors": [],
            }
        )
    logs, work = change.place / "runs", change.place / "work"

    def version(name: str, commit: str) -> Version:
        return Version(change.top, commit, change.inside, name, tests, work / name, logs)

    before, after = version("before", change.before), version("after", change.after)
    echo(t(Msg.DIFF_RUNNING, name="before", ref=options.before, count=BEFORE_RUNS))
    before_logs = run(before, prepare(before, versions), range(1, BEFORE_RUNS + 1), versions)
    listed = change.place / "unsteady.txt"
    add_wavering(listed, before_logs)
    echo(t(Msg.DIFF_RUNNING, name="after", ref=options.after, count=1))
    after_tree = prepare(after, versions)
    after_logs = run(after, after_tree, [1], versions)
    judge = _judged(change, before_logs, after_logs, tests, listed)
    if judge["found"]:
        echo(t(Msg.DIFF_RUNNING, name="after", ref=options.after, count=AFTER_RUNS))
        after_logs += run(after, after_tree, [AFTER_RUNS], versions)
        judge = _judged(change, before_logs, after_logs, tests, listed)
    named = [(log.stem, read_run(log)) for log in [*before_logs, *after_logs]]
    texts = {log: log.read_text("utf-8", "replace") for log in [*before_logs, *after_logs]}
    errors = new_script_errors([texts[p] for p in before_logs], [texts[p] for p in after_logs])
    short = short_runs(defined, named)
    lost = [LostRunModel(run=name, cause="timed_out" if one.exit_code is None else "ended")
            for name, one in named[: len(before_logs)] if not one.ran]  # fmt: skip
    undecided = _undecided(judge, bool(short), defined)
    return DiffReport.model_validate({
        **base,
        "verdict": _verdict(judge, undecided),
        "undecided": undecided,
        "judge": judge,
        "after_runs": len(after_logs),
        "short_runs": [ShortRunModel(run=s.run, defined=s.defined, reported=s.reported)
                       for s in short],
        "new_errors": [NewErrorModel(text=e.text, runs=e.runs) for e in errors],
        "base_lost": lost,
    })  # fmt: skip


def _judged(
    change: _Change, before: list[Path], after: list[Path], tests: Path, listed: Path
) -> dict[str, object]:
    return observe_result(ObserveOptions(tuple(before), tuple(after), repo=change.top,
                                         base_ref=change.before, branch_ref=change.after,
                                         tests_dir=tests, unsteady_list=listed))  # fmt: skip


def _undecided(judge: Mapping[str, object], short: bool, defined: int) -> list[Undecided]:
    """Why the runs cannot say "same" (review J): an after run that did not run, a run that
    reported fewer test functions than were written, or none counted to compare with."""
    runs = judge["runs"]
    assert isinstance(runs, list)
    why: list[Undecided] = []
    if any(one["not_run"] for one in runs):
        why.append("after_not_run")
    if short:
        why.append("short_runs")
    if defined == 0:
        why.append("none_defined")
    return why


def _verdict(judge: Mapping[str, object], undecided: list[Undecided]) -> Verdict:
    if not judge["base_ran"]:
        return "base_did_not_run"
    if judge["found"]:
        return "changed"
    return "undecided" if undecided else "same"
