"""The judging half of ``nightplay diff`` (ADR-0142), out of apps/cli/diff.py:
the writer's record, the runs on both versions and the report made of them. The verdict is
the funnel's: the before version twice, the after version once and a second time only when
the first found something; "same" only when every run reported every test function written.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from apps.cli.diff_compile import passed_before, said_errors
from apps.cli.diff_crash import GATE, crashes, gate_logs, import_tries
from apps.cli.diff_drop import DROPPED, dropped_fields, kept, runs_without, take_out
from apps.cli.diff_lfs import pointer_failures
from apps.cli.diff_runs import BEFORE_RUNS, Version, prepare, run, run_in_place
from apps.cli.diff_testfw import ADDED, add_to, added
from apps.cli.engine_layout import layout_of
from apps.cli.observe import ObserveOptions, observe_result, read_run
from apps.cli.observe_unsteady import add_wavering
from apps.cli.write import EXPORTED, REPORT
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
from core.diffcheck.runs import defined_cs_tests, defined_tests, new_script_errors, short_runs
from core.i18n import Msg, t
from core.ports_loop import CompileError, VersionPort
from core.unity.noise import noise_of

if TYPE_CHECKING:
    from apps.cli.diff_options import DiffOptions

AFTER_RUNS = 2  # the second only when the first found something (plan.py)
SAID = 200  # characters of what the writer said last, kept in the report
WRITERS = ("writer", "writer-2")  # the second only with retry_gate, when the gate failed
# Unity: values left to compare after some wavered, below which "same" is not said (ADR-0162
# addendum 1). Correctly judged runs we measured kept 13 or more, and 84% or more.
MIN_STEADY = 5
MIN_STEADY_SHARE = 0.5


@dataclass(frozen=True)
class Change:
    top: Path
    before: str  # commits
    after: str
    inside: str  # the project's folder in the repository ("." at the top)
    place: Path
    engine: str = "godot"  # the game's engine (ADR-0161 addendum 1)
    warm: Path | None = None  # Unity: the game's kept Library's folder (ADR-0161 addendum 10)


def writer_record(writer: Path) -> dict[str, object]:
    """The writer's write.json, or nothing when it is missing or cut short (review B)."""
    try:
        data = json.loads((writer / REPORT).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def writer_name(report: DiffReport) -> str:
    """The folder of the writer whose tests the report's are: the second when the gate failed
    the first one's (ADR-0150)."""
    return WRITERS[1] if report.gate_retried else WRITERS[0]


def _dropped(change: Change, writer: Path) -> dict[str, object]:
    """The report's fields of the code taken out of the trees (ADR-0161 addendum 32)."""
    records = [writer / DROPPED, change.place / DROPPED]
    fields = dropped_fields(records, change.place / "changed.md", change.inside)
    return {**fields, "test_framework_added": added(writer / ADDED)}  # addendum 33


def _writer_error(result: WriterResult | None) -> str | None:
    """What a writer that ended in an error said last (review M), or how it ended."""
    if result is None or not result.is_error:
        return None
    return result.message.strip()[:SAID] or result.subtype or "error"


def judge_report(
    options: DiffOptions,
    change: Change,
    writer: Path,
    tests: Path,
    versions: VersionPort,
    echo: Callable[[str], None],
    *,
    wrote: bool,
    passed: bool,
) -> DiffReport:
    layout = layout_of(change.engine)
    files = {p.name: p.read_text("utf-8", "replace")
             for p in sorted(tests.glob(f"*{layout.suffix}"))}  # fmt: skip
    result, seconds = _spent(writer)
    record = writer_record(writer)
    cost = result.cost_usd if result else None
    retried = writer.name != WRITERS[0]
    if retried:  # both writers' cost and minutes, as twice sums its tries' (ADR-0147)
        first, earlier = _spent(change.place / WRITERS[0])
        cost = None if cost is None or first is None or first.cost_usd is None else (
            cost + first.cost_usd)  # fmt: skip
        seconds += earlier
    counted = defined_cs_tests if layout.engine == "unity" else defined_tests
    defined = len(counted({name: text for name, text in files.items()
                           if name != layout.helper.name}))  # fmt: skip
    base: dict[str, object] = {
        "before": options.before,
        "after": options.after,
        "before_commit": change.before,
        "after_commit": change.after,
        "files": [name for name in files if name != layout.helper.name],
        "defined": defined,
        "cost_usd": cost,
        "writer_minutes": round(seconds / 60, 1),
        "writer_timed_out": record.get("timed_out") is True,
        "writer_error": _writer_error(result),
        "gate_retried": retried,
        **_dropped(change, writer),  # code the players never get, taken out (addendum 32)
    }
    gates = gate_logs(change.place / name for name in WRITERS)
    gate = crashes(gates)
    tried = import_tries(change.place / name for name in WRITERS)  # addendum 29
    base["unity_retries"] = gate.retries  # test runs only: imports apart (addendum 29, 12/21)
    base["unity_import_retries"] = tried.retries
    base["unity_import_crashes"] = list(tried.crashed)
    base["unity_fresh_imports"] = tried.fresh
    if not passed:
        last = crashes({GATE: gates.get(writer.name, "")})
        return DiffReport.model_validate(
            {
                **base,
                "unity_crashed": list(last.crashed),
                "verdict": "gate_failed" if wrote else "no_tests",
                "judge": None,
                "after_runs": 0,
                "short_runs": [],
                "new_errors": [],
            }
        )
    logs, work = change.place / "runs", change.place / "work"

    def version(name: str, commit: str) -> Version:
        return Version(change.top, commit, change.inside, name, tests, work / name, logs,
                       engine=change.engine)  # fmt: skip

    before, after = version("before", change.before), version("after", change.after)
    echo(t(Msg.DIFF_RUNNING, name="before", ref=options.before, count=BEFORE_RUNS))
    # Unity: the version before is the writer's tree the gate ran in, its Library compiled for
    # this commit; its runs follow one another there (ADR-0161 addendum 21)
    exported = _exported(writer) if change.engine == "unity" else None
    if exported is None:
        before_tree, before_pointers = prepare(before, versions, echo)
        before_logs = run(before, before_tree, range(1, BEFORE_RUNS + 1), versions, last=True)
    else:
        before_pointers, before_tree = exported, writer / "tree"
        before_logs = run_in_place(before, before_tree, range(1, BEFORE_RUNS + 1), versions)
    in_place = change.engine == "unity"  # after-2 in after-1's tree (addendum 21)
    listed = change.place / "unsteady.txt"
    add_wavering(listed, before_logs)
    echo(t(Msg.DIFF_RUNNING, name="after", ref=options.after, count=1))
    after_tree, after_pointers = prepare(after, versions, echo)
    after_game = after_tree / change.inside
    take_out(after_game, kept(writer / DROPPED))  # as the version before (addendum 32)
    framework = added(writer / ADDED)
    if framework is not None:  # the Test Framework, as the version before got it (addendum 33)
        add_to(after_game, framework)

    def first_after() -> list[Path]:
        return (run_in_place(after, after_tree, [1], versions) if in_place
                else run(after, after_tree, [1], versions))  # fmt: skip

    try:
        dropping = options.drop_editor and change.engine == "unity"
        after_logs = (runs_without(first_after, logs / "after-1.unity.log", after_game,
                                   layout.tests, change.place / DROPPED, echo)
                      if dropping else first_after())  # fmt: skip
    except CompileError:  # the version after alone does not compile: a change (addendum 20)
        base.update(_dropped(change, writer))
        broke = said_errors(logs / "after-1.unity.log")
        if broke is None:
            raise
        return DiffReport.model_validate({
            **base,
            "verdict": "changed",
            "reason": "after_compile_error",
            "after_compile": broke,
            "before_passed": passed_before(before_logs),
            "judge": None,
            "after_runs": 0,
            "short_runs": [],
            "new_errors": [],
            "lfs_pointers": before_pointers or after_pointers,
        })  # fmt: skip
    base.update(_dropped(change, writer))  # with the version after's own (addendum 32)
    by_key = change.engine == "unity"
    judge = _judged(change, before_logs, after_logs, tests, listed, by_key=by_key)
    if judge["found"]:
        echo(t(Msg.DIFF_RUNNING, name="after", ref=options.after, count=AFTER_RUNS))
        after_logs += (run_in_place(after, after_tree, [AFTER_RUNS], versions) if in_place
                       else run(after, after_tree, [AFTER_RUNS], versions, last=True))  # fmt: skip
        judge = _judged(change, before_logs, after_logs, tests, listed, by_key=by_key)
    texts = {log: log.read_text("utf-8", "replace") for log in [*before_logs, *after_logs]}
    runs = crashes({log.stem: text for log, text in texts.items()})
    # a run Unity crashed twice before its tests says nothing of the game: told apart
    named = [(log.stem, read_run(log)) for log in [*before_logs, *after_logs]
             if log.stem not in runs.crashed]  # fmt: skip
    errors = new_script_errors([texts[p] for p in before_logs], [texts[p] for p in after_logs])
    short = short_runs(defined, named)
    lost = [LostRunModel(run=name, cause="timed_out" if one.exit_code is None else "ended")
            for name, one in named if name.startswith("before") and not one.ran]  # fmt: skip
    gone = {i for i, log in enumerate(after_logs) if log.stem in runs.crashed}
    undecided = _undecided(judge, bool(short), defined, by_key=by_key, crashed=gone)
    if runs.crashed:
        undecided = ["unity_crashed", *undecided]
    missing = []  # tests failed on git LFS pointers Unity could not load (addendum 28)
    if change.engine == "unity" and (before_pointers or after_pointers):
        missing = pointer_failures(
            [(log, _games(change, before_tree, work, log)) for log in before_logs]
            + [(log, _games(change, after_tree, work, log)) for log in after_logs]
        )
        if missing:
            undecided = ["lfs_missing", *undecided]
    return DiffReport.model_validate({
        **base,
        "unity_retries": gate.retries + runs.retries,
        "unity_crashed": list(runs.crashed),
        "verdict": "undecided" if runs.crashed or missing else _verdict(judge, undecided),
        "undecided": undecided,
        "judge": judge,
        "tuned_differences": tuned_differences(judge),
        "red_values": red_values(judge),
        **set_apart(judge),
        "after_runs": len(after_logs),
        "short_runs": [ShortRunModel(run=s.run, defined=s.defined, reported=s.reported)
                       for s in short],
        "new_errors": [NewErrorModel(text=e.text, runs=e.runs) for e in errors],
        "base_lost": lost,
        "lfs_pointers": before_pointers or after_pointers,
        "lfs_missing": missing,
    })  # fmt: skip


def _games(change: Change, tree: Path, work: Path, log: Path) -> list[Path]:
    """Where a run's game was: its version's tree, run in place, or the run's own copy
    (diff_runs.run's ``tree-<n>``, the last one moved there)."""
    name, _, index = log.stem.rpartition("-")
    return [tree / change.inside, work / name / f"tree-{index}" / change.inside]


def _exported(writer: Path) -> bool | None:
    """Whether the writer's tree was made with git LFS pointers; None when the writer's place
    has no record of it (made before ADR-0161 addendum 21): the version before is made anew."""
    try:
        data = json.loads((writer / EXPORTED).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    pointers = data.get("lfs_pointers") if isinstance(data, dict) else None
    return pointers if isinstance(pointers, bool) else None


def _spent(writer: Path) -> tuple[WriterResult | None, float]:
    """A writer's result (its transcript's) and seconds (write.json; 0 when missing)."""
    transcript = writer / "write.jsonl"
    lines = transcript.read_text("utf-8", "replace").splitlines() if transcript.is_file() else []
    seconds = writer_record(writer).get("seconds", 0.0)
    return writer_result(lines), float(seconds) if isinstance(seconds, int | float) else 0.0


def _judged(
    change: Change,
    before: list[Path],
    after: list[Path],
    tests: Path,
    listed: Path,
    *,
    by_key: bool,
) -> dict[str, object]:
    noise = None
    if by_key:  # Unity: what says little of the game, set apart (ADR-0161 addendum 23)
        sources = [p.read_text("utf-8", "replace") for p in sorted(tests.rglob("*.cs"))]
        noise = noise_of(sources, [p.read_text("utf-8", "replace") for p in [*before, *after]
                                   if p.is_file()])  # fmt: skip
    judged = observe_result(ObserveOptions(tuple(before), tuple(after), repo=change.top,
                                           base_ref=change.before, branch_ref=change.after,
                                           tests_dir=tests, unsteady_list=listed,
                                           by_key=by_key, noise=noise))  # fmt: skip
    if noise is not None:
        judged["editmode_tests"] = sorted(noise.editmode_tests)
    return judged


def _undecided(
    judge: Mapping[str, object],
    short: bool,
    defined: int,
    *,
    by_key: bool = False,
    crashed: Collection[int] = (),
) -> list[Undecided]:
    """Why the runs cannot say "same" (review J): an after run that did not run, a run that
    reported fewer test functions than were written, none counted to compare with, or no
    value the before-runs showed alike (a helper that did not parse observes
    nothing, and the tests still pass; ADR-0153). Unity (``by_key``): values wavered and few
    were left (``few_steady``, ADR-0162 addendum 1). ``crashed``: the after runs Unity crashed
    twice before their tests (ADR-0161 addendum 17), not said as runs that did not run."""
    runs = judge["runs"]
    assert isinstance(runs, list)
    why: list[Undecided] = []
    if any(one["not_run"] for i, one in enumerate(runs) if i not in crashed):
        why.append("after_not_run")
    if short:
        why.append("short_runs")
    if defined == 0:
        why.append("none_defined")
    if not judge["found"] and any(
        one.get("editmode_values") or one.get("editmode_failed") for one in runs
    ):  # only they differed (addendum 23)
        why.append("editmode_destroy")
    if judge.get("steady") == 0:
        why.append("none_observed")
    elif by_key and few_steady(judge):
        why.append("few_steady")
    return why


def set_apart(judge: Mapping[str, object]) -> dict[str, object]:
    """The first after run's values set apart, and the edit mode tests (ADR-0161 addendum 23)."""
    runs = judge.get("runs")
    first = runs[0] if isinstance(runs, list) and runs and isinstance(runs[0], dict) else {}

    def rows(name: str) -> list[dict[str, object]]:
        found = first.get(name)
        return [{"key": k, "before": b, "after": a} for k, b, a in found] if isinstance(
            found, list) else []  # fmt: skip

    tests = judge.get("editmode_tests")
    return {"log_values": rows("log_values"), "editmode_values": rows("editmode_values"),
            "editmode_tests": tests if isinstance(tests, list) else []}  # fmt: skip


def few_steady(judge: Mapping[str, object]) -> bool:
    """Values wavered in the before-runs, and fewer than MIN_STEADY, or less than
    MIN_STEADY_SHARE of all, were left to compare (ADR-0162 addendum 1)."""
    steady, unsteady = judge.get("steady"), judge.get("unsteady")
    if not isinstance(steady, int) or not isinstance(unsteady, int) or unsteady == 0:
        return False
    return steady < MIN_STEADY or steady < MIN_STEADY_SHARE * (steady + unsteady)


def red_values(judge: Mapping[str, object]) -> int:
    """The red values among all values of the first after run that differed (ADR-0158); 0 for a
    record made before they were counted."""
    runs = judge.get("runs")
    first = runs[0] if isinstance(runs, list) and runs else None
    red = first.get("red") if isinstance(first, dict) else None
    if not isinstance(red, dict):
        return 0
    return sum(count for count in red.values() if isinstance(count, int))


def tuned_differences(judge: Mapping[str, object]) -> int:
    """The values of the first after run that differed when the change edits numbers alone and
    so nothing was found (ADR-0042): told at the report's head (ADR-0155)."""
    runs = judge.get("runs")
    if judge.get("found") or not judge.get("tuned") or not isinstance(runs, list) or not runs:
        return 0
    first = runs[0]
    count = first.get("differences", 0) if isinstance(first, dict) else 0
    return count if isinstance(count, int) else 0


def _verdict(judge: Mapping[str, object], undecided: list[Undecided]) -> Verdict:
    if not judge["base_ran"]:
        return "base_did_not_run"
    if judge["found"]:
        return "changed"
    return "undecided" if undecided else "same"
