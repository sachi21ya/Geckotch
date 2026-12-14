"""Tally twin results the way benchmark spec v2 counts them (ADR-0040).

What ran, what was found, and the criteria of the spec, from the result files of
``nightplay twin`` over a group of sets (hidden bugs and harmless changes). Nothing here
reads a file or changes a verdict: the verdicts are the ones in the results.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from core.i18n import Msg, t

# Benchmark spec v2 (docs/research/benchmark-spec-v2.md on r0-bench, 6c8222a).
RAN_SHARE = 0.9  # 3: a branch ran when this share of the planned runs was compared
NOT_RUN_LIMIT = 0.05  # 3: more branches than this not run in one kind fails the measurement
MISS_RATIO_LIMIT = 0.5  # misses of the twin run / misses of the baseline
FALSE_REPORT_LIMIT = 0.10  # 1: share of the reports that are harmless changes
BUG_SHARE = 0.10  # b: the assumed share of changes that are bugs
SECONDS_LIMIT = 600.0  # 5: one branch, and preparing the base, on the P cores

SUSPECT = "suspect"
INTENDED = "intended"
TUNING = "tuning"  # a change of numbers alone: neither found nor a false alarm (ADR-0042)


class Kind(StrEnum):
    BUGS = "bugs"
    BENIGN = "benign"


class Cores(StrEnum):
    P = "p"  # the run was held to the P cores (spec v2, 5)
    ALL = "all"


class Judged(StrEnum):
    PASS = "pass"
    FAIL = "fail"
    REFERENCE = "reference"  # shown, not judged
    NONE = "none"  # the spec has no criterion, or the value cannot be given


class _Record(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)


class TwinBranch(_Record):
    """The fields of one row of ``nightplay/twin-result@1`` that the tally reads."""

    branch: str
    verdict: str
    compared: int
    unpaired: list[str] = Field(default_factory=list)
    duration_s: float = 0.0
    notes: list[str] = Field(default_factory=list)


class TwinFile(_Record):
    nightplay_commit: str = ""
    unsteady: list[str] = Field(default_factory=list)
    self_check: TwinBranch | None = None
    branches: list[TwinBranch]
    retried_imports: list[str] = Field(default_factory=list)  # one per retry (ADR-0041)


@dataclass(frozen=True)
class SetRecord:
    """One measured set: the branches its set file plans, and the result it left."""

    game: str
    kind: Kind
    planned: tuple[str, ...]
    result: TwinFile | None = None
    missing: str = ""  # why there is no result, for people (the console's last line)


@dataclass(frozen=True)
class Row:
    game: str
    kind: Kind
    branch: str
    verdict: str | None  # None: the results have no row for this branch
    compared: int
    planned: int  # runs: compared + unpaired + the set's unsteady runs
    duration_s: float
    ran: bool
    reason: str  # why it did not run; empty when it ran


@dataclass(frozen=True)
class BaseGap:
    """Runs the base's own check could not compare (shown; the counting is unchanged)."""

    game: str
    kind: Kind
    runs: tuple[str, ...]


@dataclass(frozen=True)
class Longest:
    seconds: float
    game: str
    name: str  # the branch, or the kind of the set for a base


@dataclass(frozen=True)
class Meta:
    """Where the numbers come from; read from the record by the caller."""

    label: str
    commits: tuple[str, ...]
    cores: Cores | None
    cores_source: str
    plan_sha1: tuple[str, ...]
    started: str
    baseline_source: str
    remeasured_label: str = ""


@dataclass(frozen=True)
class Check:
    first: tuple[Row, ...]  # the first measurement: the 5% rule reads this
    rows: tuple[Row, ...]  # with the branches measured again in place
    remeasured: tuple[Row, ...]
    base_gaps: tuple[BaseGap, ...]
    longest_base: Longest | None
    baseline_misses: int | None
    baseline_unknown: tuple[str, ...]
    retries: tuple[tuple[Kind, int], ...] = ()  # imports run again, per kind (ADR-0041)

    def retried(self, kind: Kind) -> int:
        return sum(count for each, count in self.retries if each is kind)

    def total(self, kind: Kind) -> int:
        return sum(row.kind is kind for row in self.first)

    def ran(self, kind: Kind, *, merged: bool = False) -> int:
        rows = self.rows if merged else self.first
        return sum(row.ran for row in rows if row.kind is kind)

    def not_run_share(self, kind: Kind) -> float:
        total = self.total(kind)
        return (total - self.ran(kind)) / total if total else 0.0

    @property
    def not_run_judged(self) -> Judged:
        over = any(self.not_run_share(kind) > NOT_RUN_LIMIT for kind in Kind)
        return Judged.FAIL if over else Judged.PASS

    @property
    def found(self) -> int:
        return sum(row.verdict == SUSPECT for row in self.rows if row.kind is Kind.BUGS)

    @property
    def misses(self) -> int:
        """Bugs not reported, the ones that did not run among them (spec v2, 3)."""
        return self.total(Kind.BUGS) - self.found

    @property
    def intended(self) -> tuple[Row, ...]:
        return tuple(row for row in self.rows if row.ran and row.verdict == INTENDED)

    @property
    def tuning(self) -> tuple[Row, ...]:
        return tuple(row for row in self.rows if row.ran and row.verdict == TUNING)

    @property
    def false_alarms(self) -> tuple[Row, ...]:
        return tuple(row for row in self.rows if row.kind is Kind.BENIGN and row.verdict == SUSPECT)

    @property
    def false_report_share(self) -> float | None:
        """(1 - b) f / ((1 - b) f + b d): f over the harmless changes that ran, d over every bug."""
        benign, bugs = self.ran(Kind.BENIGN, merged=True), self.total(Kind.BUGS)
        if not benign or not bugs:
            return None
        false = (1 - BUG_SHARE) * len(self.false_alarms) / benign
        true = BUG_SHARE * self.found / bugs
        return false / (false + true) if false + true else None

    @property
    def false_report_judged(self) -> Judged:
        return _at_most(self.false_report_share, FALSE_REPORT_LIMIT)

    @property
    def miss_ratio(self) -> float | None:
        if not self.baseline_misses:
            return None
        return self.misses / self.baseline_misses

    @property
    def miss_ratio_judged(self) -> Judged:
        return _at_most(self.miss_ratio, MISS_RATIO_LIMIT)

    @property
    def longest_branch(self) -> Longest | None:
        timed = [row for row in self.rows if row.verdict is not None]
        if not timed:
            return None
        row = max(timed, key=lambda row: row.duration_s)
        return Longest(row.duration_s, row.game, row.branch)

    def time_judged(self, cores: Cores | None) -> Judged:
        """The spec judges the times on the P cores only; any other run is a reference."""
        if cores is not Cores.P:
            return Judged.REFERENCE
        longest = [each.seconds for each in (self.longest_branch, self.longest_base) if each]
        return _at_most(max(longest, default=None), SECONDS_LIMIT)

    def passed(self, cores: Cores | None) -> bool:
        judged = (
            self.not_run_judged,
            self.miss_ratio_judged,
            self.false_report_judged,
            self.time_judged(cores),
        )
        return Judged.FAIL not in judged


def tally(
    first: Sequence[SetRecord],
    again: Sequence[SetRecord] = (),
    baseline: Mapping[str, bool] | None = None,
) -> Check:
    """Count ``first``; ``again`` replaces only the branches that did not run in it.

    ``baseline`` says, per bug branch, whether the baseline found it.
    """
    first_rows = tuple(row for record in first for row in _rows(record))
    second = {(r.game, r.kind, r.branch): r for record in again for r in _rows(record)}
    replaced = {
        key: second[key]
        for row in first_rows
        if not row.ran and (key := (row.game, row.kind, row.branch)) in second
    }
    rows = tuple(replaced.get((row.game, row.kind, row.branch), row) for row in first_rows)
    bugs = [row.branch for row in rows if row.kind is Kind.BUGS]
    unknown = tuple(name for name in bugs if baseline is None or name not in baseline)
    misses = None
    if baseline is not None and not unknown:
        misses = sum(not baseline[name] for name in bugs)
    records = [*first, *again]
    bases = [
        Longest(record.result.self_check.duration_s, record.game, record.kind.value)
        for record in records
        if record.result is not None and record.result.self_check is not None
    ]
    return Check(
        first=first_rows,
        rows=rows,
        remeasured=tuple(replaced.values()),
        base_gaps=tuple(gap for record in records if (gap := _base_gap(record)) is not None),
        longest_base=max(bases, key=lambda base: base.seconds, default=None),
        baseline_misses=misses,
        baseline_unknown=unknown if baseline is not None else (),
        retries=tuple(
            (record.kind, len(record.result.retried_imports))
            for record in records
            if record.result is not None
        ),
    )


def _rows(record: SetRecord) -> list[Row]:
    result = record.result
    if result is None:
        reason = t(Msg.CHECK_REASON_NO_RESULT, detail=record.missing or "-")
        return [_lost(record, branch, reason) for branch in record.planned]
    measured = {row.branch: row for row in result.branches}
    rows = []
    for branch in record.planned:
        twin = measured.get(branch)
        if twin is None:
            rows.append(_lost(record, branch, t(Msg.CHECK_REASON_NO_ROW)))
            continue
        # Spec v2, 3: unsteady runs were planned and not compared; a suspect branch ran.
        planned = twin.compared + len(twin.unpaired) + len(result.unsteady)
        enough = planned > 0 and twin.compared >= RAN_SHARE * planned
        ran = twin.verdict == SUSPECT or enough
        reason = ""
        if not ran:
            note = twin.notes[0] if twin.notes else "-"
            reason = t(Msg.CHECK_REASON_FEW, compared=twin.compared, planned=planned, note=note)
        rows.append(
            Row(
                record.game,
                record.kind,
                branch,
                twin.verdict,
                twin.compared,
                planned,
                twin.duration_s,
                ran,
                reason,
            )
        )
    return rows


def _lost(record: SetRecord, branch: str, reason: str) -> Row:
    return Row(record.game, record.kind, branch, None, 0, 0, 0.0, False, reason)


def _base_gap(record: SetRecord) -> BaseGap | None:
    if record.result is None or record.result.self_check is None:
        return None
    runs = tuple(record.result.self_check.unpaired)
    return BaseGap(record.game, record.kind, runs) if runs else None


def _at_most(value: float | None, limit: float) -> Judged:
    if value is None:
        return Judged.NONE
    return Judged.PASS if value <= limit else Judged.FAIL
