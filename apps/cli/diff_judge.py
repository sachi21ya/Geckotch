"""The judging half of ``nightplay diff`` (ADR-0142), out of apps/cli/diff.py:
the writer's record, the runs on both versions and the report made of them. The verdict is
the funnel's: the before version twice, the after version once and a second time only when
the first found something; "same" only when every run reported every test function written.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from apps.cli.diff_runs import BEFORE_RUNS, Version, prepare, run
from apps.cli.engine_layout import layout_of
from apps.cli.observe import ObserveOptions, observe_result, read_run
from apps.cli.observe_unsteady import add_wavering
from apps.cli.write import REPORT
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
from core.ports_loop import VersionPort

if TYPE_CHECKING:
    from apps.cli.diff import DiffOptions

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
        return Version(change.top, commit, change.inside, name, tests, work / name, logs,
                       engine=change.engine)  # fmt: skip

    before, after = version("before", change.before), version("after", change.after)
    echo(t(Msg.DIFF_RUNNING, name="before", ref=options.before, count=BEFORE_RUNS))
    before_tree, before_pointers = prepare(before, versions, echo)
    before_logs = run(before, before_tree, range(1, BEFORE_RUNS + 1), versions, last=True)
    listed = change.place / "unsteady.txt"
    add_wavering(listed, before_logs)
    echo(t(Msg.DIFF_RUNNING, name="after", ref=options.after, count=1))
    after_tree, after_pointers = prepare(after, versions, echo)
    after_logs = run(after, after_tree, [1], versions)
    by_key = change.engine == "unity"
    judge = _judged(change, before_logs, after_logs, tests, listed, by_key=by_key)
    if judge["found"]:
        echo(t(Msg.DIFF_RUNNING, name="after", ref=options.after, count=AFTER_RUNS))
        after_logs += run(after, after_tree, [AFTER_RUNS], versions, last=True)
        judge = _judged(change, before_logs, after_logs, tests, listed, by_key=by_key)
    named = [(log.stem, read_run(log)) for log in [*before_logs, *after_logs]]
    texts = {log: log.read_text("utf-8", "replace") for log in [*before_logs, *after_logs]}
    errors = new_script_errors([texts[p] for p in before_logs], [texts[p] for p in after_logs])
    short = short_runs(defined, named)
    lost = [LostRunModel(run=name, cause="timed_out" if one.exit_code is None else "ended")
            for name, one in named[: len(before_logs)] if not one.ran]  # fmt: skip
    undecided = _undecided(judge, bool(short), defined, by_key=by_key)
    return DiffReport.model_validate({
        **base,
        "verdict": _verdict(judge, undecided),
        "undecided": undecided,
        "judge": judge,
        "tuned_differences": tuned_differences(judge),
        "red_values": red_values(judge),
        "after_runs": len(after_logs),
        "short_runs": [ShortRunModel(run=s.run, defined=s.defined, reported=s.reported)
                       for s in short],
        "new_errors": [NewErrorModel(text=e.text, runs=e.runs) for e in errors],
        "base_lost": lost,
        "lfs_pointers": before_pointers or after_pointers,
    })  # fmt: skip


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
    return observe_result(ObserveOptions(tuple(before), tuple(after), repo=change.top,
                                         base_ref=change.before, branch_ref=change.after,
                                         tests_dir=tests, unsteady_list=listed,
                                         by_key=by_key))  # fmt: skip


def _undecided(
    judge: Mapping[str, object], short: bool, defined: int, *, by_key: bool = False
) -> list[Undecided]:
    """Why the runs cannot say "same" (review J): an after run that did not run, a run that
    reported fewer test functions than were written, none counted to compare with, or no
    value the before-runs showed alike (a helper that did not parse observes
    nothing, and the tests still pass; ADR-0153). Unity (``by_key``): values wavered and few
    were left (``few_steady``, ADR-0162 addendum 1)."""
    runs = judge["runs"]
    assert isinstance(runs, list)
    why: list[Undecided] = []
    if any(one["not_run"] for one in runs):
        why.append("after_not_run")
    if short:
        why.append("short_runs")
    if defined == 0:
        why.append("none_defined")
    if judge.get("steady") == 0:
        why.append("none_observed")
    elif by_key and few_steady(judge):
        why.append("few_steady")
    return why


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
