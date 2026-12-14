"""A twin result (``nightplay/twin-result@1``, core/twin/table.py) as the ``nightplay ui`` page
shows it (ADR-0090): one row per check, and the values that changed with the triage's answer.

Pure: the text comes in, rows go out. Which result files there are is the app's business.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from pathlib import PurePosixPath

from pydantic import BaseModel, ConfigDict, ValidationError

from core.conditions import MISSING

SCHEMA = "nightplay/twin-result@1"
SHORT = 7
MISSING_TEXT = repr(MISSING)  # how the result writes a value one side does not have


class CheckReadError(Exception):
    """The text is not a twin result."""


class Answer(StrEnum):
    """What the triage said of a value that changed (the marks of its finding)."""

    CHANGED = "changed"  # nothing explains it: the behaviour changed
    INTENDED = "intended"  # the change itself says so
    TUNING = "tuning"  # only numbers were put in, and this amount moves with them
    # the mirrored control (ADR-0025) moves it too: the dial's reach. Not noise between two runs of
    # one version (those keys are dropped before any comparison); called 揺れ until rc11.
    CONTROLLED = "controlled"
    REPLAY = "replay"  # a recorded play left the recording on the new version (PM 11/27)


class _Loose(BaseModel):
    model_config = ConfigDict(extra="ignore")


class _Evidence(_Loose):
    key: str
    base: object = None
    other: object = None
    seen: int | None = None  # in how many of the branch's reruns it showed again (ADR-0119)


class _Finding(_Loose):
    run: str
    open_keys: list[str] = []
    moving_keys: list[str] = []
    echoed: bool = False
    controlled: bool = False
    evidence: list[_Evidence] = []


class _FunctionHit(_Loose):
    path: str
    name: str
    runs: int = 0
    unknown: str | None = None


class _LineHit(_Loose):
    path: str
    function: str | None = None
    runs: int = 0
    deleted: bool = False
    unknown: str | None = None


class _Hits(_Loose):
    """How many runs passed each changed function (core/twin/hits_table.py, ADR-0056)."""

    planned: int = 0
    same: int = 0
    functions: list[_FunctionHit] = []
    lines: list[_LineHit] = []  # ADR-0057


class _Branch(_Loose):
    branch: str
    commit: str
    verdict: str
    findings: list[_Finding] = []
    hits: _Hits | None = None
    reruns: int = 0  # ADR-0119; 0 in a result written before it, or with no reruns


class _Result(_Loose):
    schema_: str
    stamp: str
    base_commit: str
    branches: list[_Branch]

    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    @classmethod
    def read(cls, data: object) -> _Result:
        if isinstance(data, dict) and "schema" in data:
            data = {**data, "schema_": data["schema"]}
        return cls.model_validate(data)


@dataclass(frozen=True)
class ValueRow:
    branch: str
    run: str
    key: str
    before: str
    after: str
    answer: Answer
    before_missing: bool = False
    after_missing: bool = False
    verdict: str = ""  # its branch's verdict ("" for a replay row)
    seen: int | None = None  # in how many of ``reruns`` it showed again (ADR-0119)
    reruns: int = 0

    @property
    def counted(self) -> bool:
        """What the list counts as "the behaviour changed" (PM 11/27): nothing explains the
        value and its branch was reported as changed, or a recorded play left the recording."""
        if self.answer is Answer.REPLAY:
            return True
        return self.answer is Answer.CHANGED and self.verdict == "suspect"


@dataclass(frozen=True)
class Check:
    stamp: str
    at: str  # "2026-11-26 18:07"
    base: str  # short commits
    head: str
    branches: int
    changed: int  # branches reported as "the behaviour changed" (verdict suspect)
    values: tuple[ValueRow, ...]

    @property
    def found(self) -> int:
        """The rows the list counts: the same number as the rows on top of one check."""
        return sum(value.counted for value in self.values)

    @property
    def found_keys(self) -> int:
        """How many different values the counted rows are (one value, twelve runs: twelve rows)."""
        return len({value.key for value in self.values if value.counted})

    @property
    def explained(self) -> int:
        """The rows not counted, each with what explains it (rc11, PM 11/28): said beside the
        count, so a commit that only replaces a number does not read as "nothing changed"."""
        return sum(not value.counted for value in self.values)

    @property
    def explained_keys(self) -> int:
        """How many different values those rows are."""
        return len({value.key for value in self.values if not value.counted})

    # The replay check (core/ui/replay.py): None when it did not run for this check
    replay_tapes: int | None = None
    replay_diverged: int = 0
    replay_stale: tuple[tuple[str, int], ...] = ()  # (tape, frame): record these again
    # The changed functions no run passed, as (file, function), when that is known of every
    # changed function (rc12, PM 11/28): then 0 does not mean the behaviour did not change.
    unreached: tuple[tuple[str, str], ...] = ()
    # The changed lines no run passed, as (file, function or None, how many), when the functions
    # were passed and that is known of every changed line (rc13, PM 11/28).
    unreached_lines: tuple[tuple[str, str | None, int], ...] = ()
    reach_runs: int = 0  # the runs that went the compared way, which the reach is of


def parse_check(text: str) -> Check:
    try:
        result = _Result.read(json.loads(text))
    except (ValueError, ValidationError) as error:
        raise CheckReadError(str(error)) from error
    if result.schema_ != SCHEMA:
        raise CheckReadError(f"schema {result.schema_!r}, not {SCHEMA}")
    values = tuple(
        _value(branch.branch, finding, item, branch.verdict, branch.reruns)
        for branch in result.branches
        for finding in branch.findings
        for item in finding.evidence
    )
    head = result.branches[0].commit if result.branches else ""
    reach = [branch.hits for branch in result.branches if branch.hits is not None]
    unreached = tuple(pair for hits in reach for pair in _unreached(hits))
    # the functions were passed (or cannot be told), but not one changed line (rc13)
    lines = () if unreached else tuple(item for hits in reach for item in _unreached_lines(hits))
    return Check(
        stamp=result.stamp,
        at=_at(result.stamp),
        base=result.base_commit[:SHORT],
        head=head[:SHORT],
        branches=len(result.branches),
        changed=sum(branch.verdict == "suspect" for branch in result.branches),
        values=values,
        unreached=unreached,
        unreached_lines=lines,
        reach_runs=max((hits.same for hits in reach), default=0) if unreached or lines else 0,
    )


def _unreached(hits: _Hits) -> tuple[tuple[str, str], ...]:
    """Every changed function, when runs went the compared way and none of them passed any.

    Nothing when one was passed, when it cannot be told of one (unknown), or when no run went
    the compared way: only what is known is said.
    """
    functions = hits.functions
    if not functions or hits.same <= 0:
        return ()
    if any(f.runs > 0 or f.unknown is not None for f in functions):
        return ()
    return tuple((PurePosixPath(f.path).name, f.name) for f in functions)


def _unreached_lines(hits: _Hits) -> tuple[tuple[str, str | None, int], ...]:
    """Every changed line still in the new version, when runs went the compared way and none
    passed any: (file, function or None outside one, how many lines), in their order.

    Lines only deleted are left out (nothing to pass); nothing is said when one line was passed,
    when it cannot be told of one, or when no run went the compared way.
    """
    lines = [line for line in hits.lines if not line.deleted]
    if not lines or hits.same <= 0:
        return ()
    if any(line.runs > 0 or line.unknown is not None for line in lines):
        return ()
    counts: dict[tuple[str, str | None], int] = {}
    for line in lines:
        place = (PurePosixPath(line.path).name, line.function)
        counts[place] = counts.get(place, 0) + 1
    return tuple((file, function, count) for (file, function), count in counts.items())


def _at(stamp: str) -> str:
    try:
        return datetime.strptime(stamp[:15], "%Y%m%d-%H%M%S").strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return stamp


def _answer(finding: _Finding, key: str) -> Answer:
    if finding.controlled:
        return Answer.CONTROLLED
    if key in finding.open_keys:
        return Answer.CHANGED
    if key in finding.moving_keys:
        return Answer.TUNING
    return Answer.INTENDED  # explained: the change itself says so (echoed, or no open key)


def _value(
    branch: str, finding: _Finding, item: _Evidence, verdict: str, reruns: int = 0
) -> ValueRow:
    return ValueRow(
        branch=branch,
        run=finding.run,
        key=item.key,
        before=_text(item.base),
        after=_text(item.other),
        answer=_answer(finding, item.key),
        before_missing=item.base == MISSING_TEXT,
        after_missing=item.other == MISSING_TEXT,
        verdict=verdict,
        seen=item.seen if reruns else None,
        reruns=reruns,
    )


def _text(value: object) -> str:
    if value == MISSING_TEXT or value is None:
        return ""
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False)
