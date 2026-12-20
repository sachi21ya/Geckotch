"""``nightplay observe-judge``: a branch's expectation-free AI tests against the base (ADR-0059).

The runs are the output of ``godot --script res://ai_tests/run.gd``, each saved with a
last line ``NP_EXIT <code>`` (124: stopped at the time limit). The base runs three
times, the branch twice; the branch is found when all its runs show the same thing (the
two-run rule of the Monday comparison, ADR-0060). With ``--repo``, the diff between the
two refs says what the change explains (core.twin.change). With ``--triage-dir``, a found
branch is put to triage (ADR-0061, ``apps.cli.observe_triage``).
"""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from adapters.vcs_git.worktrees import GitWorktrees
from apps.cli.observe_aside import set_aside
from apps.cli.observe_triage import TriageInput, triage
from core.model.external import FileChange
from core.observe import (
    Baseline,
    Difference,
    ObservedRun,
    ObservedVerdict,
    found_in_all,
    judge,
    parse_run,
)
from core.observe.shape import RED, red_first
from core.observe.sweep import new_errors_only
from core.ports import WorkspaceError
from core.tape.entry import VALUE_SHOWN, cut_value
from core.twin.change import read_change
from core.unity.noise import Noise

EXIT = "NP_EXIT "
TIMED_OUT = 124
SHOWN = 5  # differences written per run
__all__ = ["VALUE_SHOWN", "ObserveOptions", "execute_observe", "observe_result", "read_run"]


@dataclass(frozen=True)
class ObserveOptions:
    base: tuple[Path, ...]
    branch: tuple[Path, ...]
    repo: Path | None = None
    base_ref: str = ""
    branch_ref: str = ""
    tests_only: bool = False  # AI tests that assert: only how each test went
    triage_dir: Path | None = None
    triage_template: Path | None = None
    tests_dir: Path | None = None
    sweep: bool = False  # the scene sweep's runs: a gone error is no finding (ADR-0095)
    unsteady_list: Path | None = None  # the game's keys that ever wavered (ADR-0115)
    # Unity's D: only the keys that wavered are left out, and lists are aligned (ADR-0162)
    by_key: bool = False
    # Unity's D: differences set apart, not counted (ADR-0161 addendum 23)
    noise: Noise | None = None


def read_run(path: Path) -> ObservedRun:
    text = path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""
    code: int | None = None
    for line in reversed(text.splitlines()):
        if line.startswith(EXIT):
            value = int(line[len(EXIT) :].strip() or TIMED_OUT)
            code = None if value == TIMED_OUT else value
            break
    return parse_run(text, exit_code=code)


def execute_observe(options: ObserveOptions, *, echo: Callable[[str], None]) -> int:
    echo(json.dumps(observe_result(options), ensure_ascii=False))
    return 0


def observe_result(options: ObserveOptions) -> dict[str, object]:
    """The judgement of the branch's runs against the base's, as observe-judge prints it."""
    known = _listed(options.unsteady_list)
    base = Baseline.of(
        [read_run(path) for path in options.base], known_unsteady=known, by_key=options.by_key
    )
    files = _files(options)
    change = None if options.tests_only or files is None else read_change(files)
    verdicts = [
        judge(base, read_run(path), change, tests_only=options.tests_only, align=options.by_key)
        for path in options.branch
    ]
    asides = [set_aside(verdict, options.noise) for verdict in verdicts]
    verdicts = [kept for kept, _ in asides]
    if options.sweep:
        verdicts = [new_errors_only(verdict) for verdict in verdicts]
    found = found_in_all(verdicts)
    triaged = None
    if found and options.triage_dir is not None and options.triage_template is not None:
        given = TriageInput(
            options.triage_dir, options.triage_template, options.tests_dir, options.branch_ref
        )
        triaged = triage(given, verdicts, files or ())
    return {
        "found": found and not (triaged and triaged["dropped"]),
        "found_before_triage": found,
        "base_ran": base.ran,
        "steady": len(base.values),
        "unsteady": len(base.unsteady),
        "known_unsteady": len(known),
        "runs": [
            {**_run_json(verdict), **aside}
            for verdict, (_, aside) in zip(verdicts, asides, strict=True)
        ],
        "tuned": list(verdicts[0].tuned) if verdicts else [],
        "change_read": change is not None,
        "triage": triaged,
    }


def _listed(path: Path | None) -> set[str]:
    if path is None or not path.is_file():
        return set()
    return {line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()}


def _files(options: ObserveOptions) -> tuple[FileChange, ...] | None:
    if options.repo is None:
        return None
    try:
        return GitWorktrees(options.repo, options.repo).changes(
            options.base_ref, options.branch_ref
        )
    except WorkspaceError:
        return None


def _run_json(verdict: ObservedVerdict) -> dict[str, object]:
    ordered = red_first((d.key, d.base, d.branch) for d in verdict.differences)
    return {
        "found": verdict.found,
        "not_run": verdict.not_run,
        "failed": list(verdict.failed),
        "differences": len(verdict.differences),
        "explained": len(verdict.explained),
        "shown": [[d.key, d.base, d.branch] for d in _first(verdict.differences)],
        # every difference's kind counted, and the first ones with red values first (ADR-0158)
        "red": _red_counts(ordered),
        "red_first": [list(v) for v in ordered[:SHOWN]],
        # it only lost its last values, and how it ended (ADR-0132)
        "cut": verdict.cut,
        "ending": verdict.ending,
        # where its tape diverged: each differing value, recorded -> replayed (PM 11/28)
        "tape_values": [
            [key, cut_value(recorded), cut_value(replayed)]
            for key, recorded, replayed in verdict.tape_values[:SHOWN]
        ],
    }


def _red_counts(ordered: Sequence[tuple[str, str, str | None, str]]) -> dict[str, int]:
    counts = {name: sum(v[3] == name for v in ordered) for name in RED}
    return {name: count for name, count in counts.items() if count}


def _first(items: Sequence[Difference]) -> Sequence[Difference]:
    return items[:SHOWN]
