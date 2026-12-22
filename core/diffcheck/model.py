"""The writer's last line and D's report, as pydantic models (CLAUDE.md: an LLM's output is
checked by pydantic before it is used).

``claude -p --output-format stream-json`` ends with one ``{"type": "result", ...}`` line: its
cost and whether it ended in an error are taken from there. A line of another shape is no
result (the report then says the cost is not known). The tests the writer wrote are its other
output: the gate checks them (apps/cli/write_gate.py)."""

from __future__ import annotations

import json
from collections.abc import Iterable
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

Verdict = Literal["changed", "same", "undecided", "base_did_not_run", "gate_failed", "no_tests"]
# why the judge's "not found" is no "same" (review rc19d J)
# none_observed: no value every before-run showed alike, so no value is compared
# few_steady (Unity): values wavered in the before-runs and fewer than MIN_STEADY, or less than
# half of all, were left to compare (ADR-0162 addendum 1)
# base_compile_error (Unity): the version before did not compile on this Unity, so nothing ran
# (ADR-0161 addendum 19)
# editmode_destroy (Unity): only values of tests in whose runs Unity said Object.Destroy may not be
# called from edit mode differed (ADR-0161 addendum 23)
# lfs_missing (Unity): tests failed where Unity could not load files that were their git LFS
# pointers, the contents not fetched (ADR-0161 addendum 28)
Undecided = Literal[
    "lfs_missing",
    "after_not_run",
    "short_runs",
    "none_defined",
    "none_observed",
    "few_steady",
    "unity_crashed",
    "base_compile_error",
    "editmode_destroy",
]


class WriterResult(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    type: Literal["result"]
    subtype: str = ""
    is_error: bool = False
    cost_usd: float | None = Field(default=None, alias="total_cost_usd", ge=0)
    turns: int | None = Field(default=None, alias="num_turns", ge=0)
    message: str = Field(default="", alias="result")  # what it said last ("Not logged in ...")


def writer_result(lines: Iterable[str]) -> WriterResult | None:
    """The last result line of a writer's transcript that has the result's shape."""
    found = None
    for line in lines:
        try:
            data = json.loads(line)
        except ValueError:
            continue
        if not isinstance(data, dict) or data.get("type") != "result":
            continue
        try:
            found = WriterResult.model_validate(data)
        except ValidationError:
            found = None
    return found


class ShortRunModel(BaseModel):
    run: str
    defined: int
    reported: int


class LostRunModel(BaseModel):
    """A run of the version before that did not run its tests to the end (ADR-0142 addendum 3)."""

    run: str  # before-1, before-2
    cause: Literal["ended", "timed_out"]  # it ended by itself having said nothing, or was stopped


class TryModel(BaseModel):
    """One try of D written twice (ADR-0147): its verdict and its own report."""

    number: int  # 1, 2
    verdict: Verdict | None  # None: it ended without a report (git, Godot, the ref)
    report: str | None  # its report.md
    cost_usd: float | None
    exit_code: int


class NewErrorModel(BaseModel):
    text: str
    runs: int


class CompileModel(BaseModel):
    """The compiler's errors when a version did not compile (ADR-0161 addenda 19 and 20)."""

    codes: dict[str, int]  # each CS number and its lines
    lines: int  # error lines, each counted once
    first: str  # the first error line
    log: str  # Unity's log that said them
    # the platforms whose build support this Unity seems to lack (Unity Hub's names), and the
    # Editor scripts whose CS0234 says so (ADR-0161 addendum 26)
    modules: list[str] = []
    module_files: list[str] = []


class AsideValueModel(BaseModel):
    """A value set apart from what is counted (ADR-0161 addendum 23), as the first after run
    showed it; JSON texts, after None when the run no longer showed it."""

    key: str
    before: str
    after: str | None


class DiffReport(BaseModel):
    """What ``nightplay diff`` found, kept beside its table (report.json)."""

    format: Literal["nightplay/diff@1"] = "nightplay/diff@1"
    before: str
    after: str
    before_commit: str
    after_commit: str
    verdict: Verdict
    undecided: list[Undecided] = []
    files: list[str]  # the test files the writer wrote
    defined: int  # test functions in them
    cost_usd: float | None
    writer_minutes: float
    writer_timed_out: bool
    writer_error: str | None = None  # it ended in an error: what it said, or how it ended
    # the gate failed the first writer's tests and a second wrote them (ADR-0150): the
    # fields above are the second's, but cost_usd and writer_minutes are both writers' sum
    gate_retried: bool = False
    # Unity's test runs (the gate's, before-N, after-N) run once more after a native crash before
    # any test started, and those that crashed both times (ADR-0161 addendum 17)
    unity_retries: int = 0
    # the writers' imports that went through only on the third try, on a Library made anew
    # after two crashes (ADR-0161 addendum 29)
    unity_fresh_imports: int = 0
    # the writers' imports started again after a crash, apart from unity_retries (the test
    # runs'), and the logs of the tries that crashed (ADR-0161 addendum 29, 12/21)
    unity_import_retries: int = 0
    unity_import_crashes: list[str] = []
    unity_crashed: list[str] = []
    # code the players never get (under an Editor folder or a test asmdef) that this Unity could
    # not compile, taken out of both versions' trees, and those of them the change's diff
    # touches (ADR-0161 addendum 32)
    editor_dropped: list[str] = []
    editor_dropped_in_diff: list[str] = []
    # the Test Framework's version added to both copies' manifest, the project not listing it;
    # None when nothing was added (ADR-0161 addendum 33)
    test_framework_added: str | None = None
    base_compile: CompileModel | None = None
    # the version after alone did not compile on this Unity: a change, the change having broken
    # the build; the tests that passed on the version before (ADR-0161 addendum 20)
    reason: Literal["after_compile_error"] | None = None
    after_compile: CompileModel | None = None
    before_passed: int | None = None
    judge: dict[str, object] | None  # observe's judgement (apps/cli/observe.py), as it is
    # values of the first after run that differed in a change of numbers alone, not counted as a
    # change (ADR-0042); the report's head says how many (ADR-0155)
    tuned_differences: int = 0
    # values of the first after run of a kind that is mostly a bug, among all (ADR-0158)
    red_values: int = 0
    # Unity (ADR-0161 addendum 23): the game's log lines a written test took as values, and
    # the values of tests in whose runs Unity said Object.Destroy may not be called from edit
    # mode, which differed and are not counted; and those tests
    log_values: list[AsideValueModel] = []
    editmode_values: list[AsideValueModel] = []
    editmode_tests: list[str] = []
    # a version's tree was made with its git LFS files as their pointers, the contents missing
    # (ADR-0160)
    lfs_pointers: bool = False
    # the pointers Unity could not load in runs with a failed test (ADR-0161 addendum 28)
    lfs_missing: list[str] = []
    after_runs: int
    short_runs: list[ShortRunModel]
    base_lost: list[LostRunModel] = []
    new_errors: list[NewErrorModel]
    # written twice (ADR-0147): every try, and those that told a change. The fields above are
    # then the try whose answer is the verdict's, but cost_usd and writer_minutes are the sum.
    tries: list[TryModel] = []
    notified_by: list[int] = []
