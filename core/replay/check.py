"""The replay check (PM 11/27): each recorded play (a tape) played to its end on the old and
on the new version of the game, the second check behind the page's one button.

Pure: what each run saw comes in, one verdict per tape goes out, and the report is read and
written as JSON beside the twin's result (``<results>/replay/<stamp>.json``).

- The old version must reach the tape's end, the same as the recording, every time. When it
  does not, the tape is stale: it was recorded too far from the old version, and what the new
  version does says nothing. The page asks for the play to be recorded again.
- Then the new version diverging is the finding: its earliest frame, and the values that
  differ there.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, ValidationError

SCHEMA = "nightplay/replay-check@1"


class ReplayReadError(Exception):
    """The text is not a replay report."""


class TapeState(StrEnum):
    SAME = "same"  # the new version went through the same states to the end
    DIVERGED = "diverged"  # the new version left the recording at ``frame``
    STALE = "stale"  # the old version left it: record the play again
    FAILED = "failed"  # a run did not run (Godot, the tape): nothing to say


@dataclass(frozen=True)
class RunSeen:
    """One replay of a tape: where it first left the recording (None: never)."""

    diverged_at: int | None
    keys: tuple[str, ...]  # the values that differ at that frame
    reason: str | None  # "print", "missing", "watch"
    # (key, recorded, replayed) as JSON for each of ``keys``: a changed sound is named (ADR-0096)
    values: tuple[tuple[str, str, str], ...] = ()


@dataclass(frozen=True)
class TapeVerdict:
    tape: str  # the tape's file name
    state: TapeState
    frame: int | None = None
    keys: tuple[str, ...] = ()
    base_runs: int = 0
    head_runs: int = 0
    values: tuple[tuple[str, str, str], ...] = ()  # the first run's, at ``frame``


def judge_tape(
    tape: str, base: Sequence[RunSeen | None], head: Sequence[RunSeen | None]
) -> TapeVerdict:
    """None for a run that did not run."""
    runs = len(base), len(head)
    if not base or any(run is None for run in base):
        return TapeVerdict(tape, TapeState.FAILED, None, (), *runs)
    olds = [run for run in base if run is not None and run.diverged_at is not None]
    if olds:  # the new version is not needed (nor played) to say this
        first = min(olds, key=lambda run: run.diverged_at or 0)
        return TapeVerdict(tape, TapeState.STALE, first.diverged_at, first.keys, *runs,
                           values=first.values)  # fmt: skip
    if not head or any(run is None for run in head):
        return TapeVerdict(tape, TapeState.FAILED, None, (), *runs)
    news = [run for run in head if run is not None and run.diverged_at is not None]
    if not news:
        return TapeVerdict(tape, TapeState.SAME, None, (), *runs)
    first = min(news, key=lambda run: run.diverged_at or 0)
    return TapeVerdict(tape, TapeState.DIVERGED, first.diverged_at, first.keys, *runs,
                       values=first.values)  # fmt: skip


@dataclass(frozen=True)
class ReplayReport:
    stamp: str  # the twin's result it belongs to
    base: str
    head: str
    tapes: tuple[TapeVerdict, ...]

    @property
    def diverged(self) -> int:
        return sum(v.state is TapeState.DIVERGED for v in self.tapes)

    @property
    def stale(self) -> int:
        return sum(v.state is TapeState.STALE for v in self.tapes)

    def to_text(self) -> str:
        return (
            _Report(
                schema_=SCHEMA,
                stamp=self.stamp,
                base=self.base,
                head=self.head,
                tapes=[
                    _Tape(
                        tape=v.tape,
                        state=v.state,
                        frame=v.frame,
                        keys=list(v.keys),
                        base_runs=v.base_runs,
                        head_runs=v.head_runs,
                        values=[list(one) for one in v.values],
                    )
                    for v in self.tapes
                ],
            ).model_dump_json(by_alias=True, indent=1)
            + "\n"
        )


class _Tape(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    tape: str
    state: TapeState
    frame: int | None = None
    keys: list[str] = []
    base_runs: int = 0
    head_runs: int = 0
    values: list[tuple[str, str, str]] = []


class _Report(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)
    schema_: str = Field(alias="schema", pattern=f"^{SCHEMA}$")
    stamp: str
    base: str
    head: str
    tapes: list[_Tape] = []


def parse_report(text: str) -> ReplayReport:
    try:
        report = _Report.model_validate_json(text)
    except ValidationError as error:
        raise ReplayReadError(str(error)) from error
    tapes = tuple(TapeVerdict(t.tape, t.state, t.frame, tuple(t.keys), t.base_runs, t.head_runs,
                              tuple(t.values))
                  for t in report.tapes)  # fmt: skip
    return ReplayReport(report.stamp, report.base, report.head, tapes)
