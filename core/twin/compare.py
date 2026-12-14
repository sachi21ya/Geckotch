"""Compare two runs of the same plan, and learn what the base disagrees on by itself.

NightPlay's frame gate makes a game repeat itself: the same seed and the same inputs
give the same states (ADR-0014). So the base version and a changed version, run with
the same plan, can be compared key by key and frame by frame, and the first frame a key
differs is where the change first showed (ADR-0022).

Not everything repeats: a value read from the wall clock, a node freed when a sound
ends. Two runs of the base itself show which keys those are; they are masked.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Final

from core.model import JsonValue
from core.twin.trace import Emission, Sample, Segment, Trace

SIGNAL_PREFIX = "sig."
RUN_END = "run.end"  # the last frame of each run, when they are not the same
TEST_STATUS = "test.status"  # pass / fail of a test, when they are not the same
# Keys that belong to one run: noise in them says nothing about other runs.
_RUN_SCOPED = ("note.", "run.", "test.")
_ORDINAL = re.compile(r"#\d+")


class _Missing:
    """The value of a key a run does not have (not the same as null)."""

    def __repr__(self) -> str:
        return "<none>"


MISSING: Final = _Missing()

type Value = JsonValue | _Missing


@dataclass(frozen=True)
class KeyDiff:
    """A key whose value is not the same in both runs, at the first frame it differs."""

    key: str
    frame: int
    base: Value
    other: Value


@dataclass(frozen=True)
class RunDiff:
    keys: tuple[KeyDiff, ...]  # in the order they appeared
    base_end: int
    other_end: int

    @property
    def first_frame(self) -> int | None:
        return self.keys[0].frame if self.keys else None


def compare(
    base: Trace,
    other: Trace,
    *,
    base_start: Mapping[str, JsonValue] | None = None,
    other_start: Mapping[str, JsonValue] | None = None,
) -> RunDiff:
    """Where ``other`` first differs from ``base``, key by key.

    The runs are compared up to the end of the shorter one: after a run stopped there
    is nothing fair to compare, and the different ends are reported as ``run.end``.
    Only keys a run wrote are looked at; ``*_start`` is what held before the traces.
    """
    horizon = min(base.end, other.end)
    state_a: dict[str, JsonValue] = dict(base_start or {})
    state_b: dict[str, JsonValue] = dict(other_start or {})
    by_frame_a = _by_frame(base.samples, horizon)
    by_frame_b = _by_frame(other.samples, horizon)
    found: dict[str, KeyDiff] = {}
    for frame in sorted(by_frame_a.keys() | by_frame_b.keys()):
        touched = _apply(by_frame_a.get(frame, ()), state_a)
        touched |= _apply(by_frame_b.get(frame, ()), state_b)
        for key in touched:
            if key in found:
                continue
            value_a: Value = state_a.get(key, MISSING) if key in state_a else MISSING
            value_b: Value = state_b.get(key, MISSING) if key in state_b else MISSING
            if not same_json(value_a, value_b):
                found[key] = KeyDiff(key, frame, value_a, value_b)
    diffs = list(found.values())
    diffs += _signal_diffs(_emissions(base, horizon), _emissions(other, horizon))
    if base.end != other.end:
        diffs.append(KeyDiff(RUN_END, horizon, base.end, other.end))
    diffs.sort(key=lambda diff: (diff.frame, diff.key))
    return RunDiff(tuple(diffs), base.end, other.end)


def compare_segments(base: Segment, other: Segment) -> RunDiff:
    """Compare one test as the two versions ran it."""
    diff = compare(base.trace, other.trace, base_start=base.start, other_start=other.start)
    end = min(diff.base_end, diff.other_end)
    more: list[KeyDiff] = []
    for key in sorted(base.notes.keys() | other.notes.keys()):
        ours: Value = base.notes.get(key, MISSING)
        theirs: Value = other.notes.get(key, MISSING)
        if not same_json(ours, theirs):
            more.append(KeyDiff(key, end, ours, theirs))
    if base.status != other.status:
        more.append(KeyDiff(TEST_STATUS, end, base.status, other.status))
    return RunDiff((*diff.keys, *more), diff.base_end, diff.other_end)


def run_scoped(key: str) -> bool:
    """A key that says something about its own run only (a test's status, a run's end)."""
    return key.startswith(_RUN_SCOPED)


def generalize(key: str) -> str:
    """A key without the ordinal of its node: ``node.door#3.open`` -> ``node.door#*.open``."""
    return _ORDINAL.sub("#*", key)


@dataclass(frozen=True)
class NoiseMask:
    """Keys that two runs of the same version do not agree on."""

    keys: frozenset[str] = frozenset()  # generalized; noise in every run
    per_run: Mapping[str, frozenset[str]] = field(default_factory=dict)

    @staticmethod
    def learn(diffs: Mapping[str, RunDiff]) -> NoiseMask:
        """From comparing a version with itself, run by run."""
        everywhere: set[str] = set()
        per_run: dict[str, frozenset[str]] = {}
        for run_id, diff in diffs.items():
            keys = {d.key for d in diff.keys}
            own = {key for key in keys if key.startswith(_RUN_SCOPED)}
            if RUN_END in keys:
                # The run itself is not steady: the base ran it to different lengths, so
                # everything in it is sampled at shifted moments. What it disagrees on is
                # this run's noise, not a key's.
                own = keys | {generalize(key) for key in keys}
            everywhere |= {generalize(key) for key in keys - own}
            if own:
                per_run[run_id] = frozenset(own)
        return NoiseMask(frozenset(everywhere), per_run)

    def covers(self, run_id: str, key: str) -> bool:
        own = self.per_run.get(run_id, frozenset())
        return generalize(key) in self.keys or key in own or generalize(key) in own

    def apply(self, run_id: str, diff: RunDiff) -> RunDiff:
        kept = tuple(d for d in diff.keys if not self.covers(run_id, d.key))
        return RunDiff(kept, diff.base_end, diff.other_end)

    def __or__(self, other: NoiseMask) -> NoiseMask:
        per_run = dict(self.per_run)
        for run_id, keys in other.per_run.items():
            per_run[run_id] = per_run.get(run_id, frozenset()) | keys
        return NoiseMask(self.keys | other.keys, per_run)


# --- helpers ----------------------------------------------------------------------------


def _by_frame(samples: Iterable[Sample], horizon: int) -> dict[int, list[Sample]]:
    out: dict[int, list[Sample]] = {}
    for sample in samples:
        if sample.frame <= horizon:
            out.setdefault(sample.frame, []).append(sample)
    return out


def _apply(samples: Iterable[Sample], state: dict[str, JsonValue]) -> set[str]:
    touched: set[str] = set()
    for sample in samples:
        state.update(sample.changed)
        touched.update(sample.changed)
        for key in sample.gone:
            state.pop(key, None)
            touched.add(key)
    return touched


def _emissions(trace: Trace, horizon: int) -> dict[str, list[Emission]]:
    out: dict[str, list[Emission]] = {}
    for sample in trace.samples:
        for emission in sample.signals:
            if emission.frame <= horizon:
                out.setdefault(emission.name, []).append(emission)
    return out


def _signal_diffs(
    base: Mapping[str, list[Emission]], other: Mapping[str, list[Emission]]
) -> list[KeyDiff]:
    out: list[KeyDiff] = []
    for name in sorted(base.keys() | other.keys()):
        ours, theirs = base.get(name, []), other.get(name, [])
        for index in range(max(len(ours), len(theirs))):
            a = ours[index] if index < len(ours) else None
            b = theirs[index] if index < len(theirs) else None
            if a is not None and b is not None and a.frame == b.frame and same_json(a.args, b.args):
                continue
            frame = min(e.frame for e in (a, b) if e is not None)
            out.append(KeyDiff(SIGNAL_PREFIX + name, frame, _emitted(a), _emitted(b)))
            break
    return out


def _emitted(emission: Emission | None) -> Value:
    return MISSING if emission is None else [emission.frame, list(emission.args)]


def same_json(a: object, b: object) -> bool:
    """Equal as JSON: 1 and 1.0 are the same number, but true is not 1."""
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a == b
    if isinstance(a, list | tuple) and isinstance(b, list | tuple):
        return len(a) == len(b) and all(same_json(x, y) for x, y in zip(a, b, strict=True))
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(same_json(a[key], b[key]) for key in a)
    return a == b
