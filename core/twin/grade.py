"""The shape of a difference between twin runs (ADR-0022).

"Different" is not "broken": a tuned number moves every position after it, and
everything that happens later happens at another frame. So a difference is graded by
what it is made of, strongest first:

- outcome:  something else happened: another text, another count, another signal
  argument; or something is there in one version only.
- stalled:  the base went on (the next scene, the next signal) and the other version
  stayed where it was for the rest of the run.
- drift:    the same things happened, at other frames or with other amounts. Of these,
  a drift is "moving" when an amount that changes during the run took other values
  (a car that drives another line), as against a setting that reads another amount
  from start to end, or the same amounts at other frames (ADR-0031).

To tell "what" from "when", a key is not compared frame by frame here but as the
sequence of values it took, with every amount taken out: floats, digits inside texts,
the content of long lists (only their size is known), and counters that tick with
nearly every sample.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum

from core.model import JsonValue
from core.twin.compare import (
    MISSING,
    RUN_END,
    SIGNAL_PREFIX,
    TEST_STATUS,
    RunDiff,
    Value,
    same_json,
)
from core.twin.trace import NOTE_PREFIX, Trace

DEFAULT_STALL_FRAMES = 300
_AMOUNT = "~"
_DIGITS = re.compile(r"\d+")
_CLOCK_MIN_CHANGES = 4
_CLOCK_SHARE = 0.5


class Shape(StrEnum):
    NONE = "none"
    DRIFT = "drift"
    STALLED = "stalled"
    OUTCOME = "outcome"

    @property
    def rank(self) -> int:
        return _RANK[self]

    @property
    def strong(self) -> bool:
        """Says that what happened is different, not only when or how much."""
        return self in (Shape.STALLED, Shape.OUTCOME)


_RANK = {Shape.NONE: 0, Shape.DRIFT: 1, Shape.STALLED: 2, Shape.OUTCOME: 3}


@dataclass(frozen=True)
class Evidence:
    key: str
    shape: Shape
    frame: int  # the first frame the key differed
    base: Value
    other: Value
    # A drift in which an amount that changes during the run took other values.
    moving: bool = False


@dataclass(frozen=True)
class Graded:
    shape: Shape  # the strongest of the evidence
    evidence: tuple[Evidence, ...]  # strongest first, then in the order they appeared


def grade(
    base: Trace,
    other: Trace,
    diff: RunDiff,
    *,
    base_start: Mapping[str, JsonValue] | None = None,
    other_start: Mapping[str, JsonValue] | None = None,
    stall_frames: int = DEFAULT_STALL_FRAMES,
) -> Graded:
    """Grade every key of ``diff`` (already without noise) from the two traces."""
    horizon = min(base.end, other.end)
    keys = {d.key for d in diff.keys if not d.key.startswith((SIGNAL_PREFIX, NOTE_PREFIX))}
    lines_a = _timelines(base, keys, base_start or {}, horizon)
    lines_b = _timelines(other, keys, other_start or {}, horizon)
    samples = [sample.frame for sample in base.samples if sample.frame <= horizon]
    signals_a = _signal_lines(base, horizon)
    signals_b = _signal_lines(other, horizon)
    evidence: list[Evidence] = []
    for d in diff.keys:
        if d.key == RUN_END:
            shape = Shape.DRIFT
        elif d.key == TEST_STATUS:
            shape = Shape.OUTCOME
        elif d.key.startswith(NOTE_PREFIX):
            # A value of the test as a whole: another amount is drift, anything else is not.
            same = d.base is not MISSING and d.other is not MISSING
            same = same and same_json(_without_amounts(d.base), _without_amounts(d.other))
            shape = Shape.DRIFT if same else Shape.OUTCOME
        elif d.key.startswith(SIGNAL_PREFIX):
            name = d.key[len(SIGNAL_PREFIX) :]
            shape = _sequence_shape(
                signals_a.get(name, []), signals_b.get(name, []), horizon, stall_frames
            )
        else:
            shape = _key_shape(
                d.key, lines_a[d.key], lines_b[d.key], samples, horizon, stall_frames
            )
            moving = shape is Shape.DRIFT and _moving(lines_a[d.key], lines_b[d.key])
            evidence.append(Evidence(d.key, shape, d.frame, d.base, d.other, moving))
            continue
        evidence.append(Evidence(d.key, shape, d.frame, d.base, d.other))
    evidence.sort(key=lambda item: -item.shape.rank)  # stable: the order of appearance stays
    strongest = evidence[0].shape if evidence else Shape.NONE
    return Graded(strongest, tuple(evidence))


# --- one key ----------------------------------------------------------------------------

type _Line = list[tuple[int, Value]]  # (frame, value) at every change


def _key_shape(
    key: str, base: _Line, other: _Line, samples: Sequence[int], horizon: int, stall_frames: int
) -> Shape:
    if _never_there(base) or _never_there(other):
        return Shape.OUTCOME
    if _is_clock(base, samples):
        return Shape.DRIFT
    return _sequence_shape(_steps(base), _steps(other), horizon, stall_frames)


def _sequence_shape(base: _Line, other: _Line, horizon: int, stall_frames: int) -> Shape:
    """Compare what happened, in order, whatever the frames."""
    shorter, longer = (other, base) if len(other) < len(base) else (base, other)
    if not all(same_json(a, b) for (_, a), (_, b) in zip(shorter, longer, strict=False)):
        return Shape.OUTCOME
    if len(shorter) == len(longer):
        return Shape.DRIFT
    # One version is the other's beginning. It may only be late: that is told from how
    # long it had to catch up.
    went_on_at = longer[len(shorter)][0]
    if horizon - went_on_at < stall_frames:
        return Shape.DRIFT
    return Shape.STALLED if shorter is other else Shape.OUTCOME


def _moving(base: _Line, other: _Line) -> bool:
    """An amount that changes during the run, and took other values in the other version."""
    ours = [value for _, value in base if value is not MISSING]
    theirs = [value for _, value in other if value is not MISSING]
    if len(ours) < 2 and len(theirs) < 2:
        return False  # one value from start to end in both: a setting
    same = len(ours) == len(theirs) and all(
        same_json(a, b) for a, b in zip(ours, theirs, strict=True)
    )
    return not same  # the same values at other frames are only late


def _never_there(line: _Line) -> bool:
    return all(value is MISSING for _, value in line)


def _is_clock(base: _Line, samples: Sequence[int]) -> bool:
    """A value that changes with more than half of the samples it lives through."""
    changes = [frame for frame, value in base if value is not MISSING and frame > 0]
    if len(changes) < _CLOCK_MIN_CHANGES:
        return False
    lived = sum(1 for frame in samples if frame >= changes[0])
    return len(changes) > _CLOCK_SHARE * lived


def _steps(line: _Line) -> _Line:
    """The values without their amounts, each once while it lasted."""
    out: _Line = []
    for frame, value in line:
        plain = value if value is MISSING else _without_amounts(value)
        if not out or not same_json(out[-1][1], plain):
            out.append((frame, plain))
    return out


def _without_amounts(value: object) -> JsonValue:
    if isinstance(value, bool) or value is None or isinstance(value, int):
        return value
    if isinstance(value, float):
        return _AMOUNT
    if isinstance(value, str):
        return _DIGITS.sub("#", value)
    if isinstance(value, list | tuple):
        return [_without_amounts(item) for item in value]
    if isinstance(value, dict):
        if value.keys() == {"n", "h"}:  # a long list: the observer kept its size and a hash
            return {"n": _without_amounts(value["n"])}
        return {str(key): _without_amounts(item) for key, item in value.items()}
    return str(value)


# --- reading the traces -----------------------------------------------------------------


def _timelines(
    trace: Trace, keys: set[str], start: Mapping[str, JsonValue], horizon: int
) -> dict[str, _Line]:
    out: dict[str, _Line] = {key: [(0, start.get(key, MISSING))] for key in keys}
    for sample in trace.samples:
        if sample.frame > horizon:
            break
        for key in keys & sample.changed.keys():
            _step(out[key], sample.frame, sample.changed[key])
        for key in sample.gone:
            if key in keys:
                _step(out[key], sample.frame, MISSING)
    return out


def _step(line: _Line, frame: int, value: Value) -> None:
    """A trace may repeat a value that did not change; a line holds changes only."""
    if not same_json(line[-1][1], value):
        line.append((frame, value))


def _signal_lines(trace: Trace, horizon: int) -> dict[str, _Line]:
    out: dict[str, _Line] = {}
    for sample in trace.samples:
        for emission in sample.signals:
            if emission.frame <= horizon:
                args = _without_amounts(list(emission.args))
                out.setdefault(emission.name, []).append((emission.frame, args))
    return out
