"""What the twin observer wrote during one run (ADR-0022).

The observer (godot_addon/twin/observer.gd) writes one JSON line per sample: the keys
whose value changed since the last sample, the keys that are gone, and the signals that
fired. A game that hangs or is killed leaves its last line cut short; such a line, and
anything that is not a sample, is skipped rather than refused, because the trace of a
broken run is exactly the one that must stay readable.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from core.model import JsonValue

START_MARK = "> "  # "> <script>::<test>": a test begins
END_MARK = "< "  # "< pass" / "< fail" / "< pending": it is over
NOTE_PREFIX = "note."  # values the test framework's hook adds at the end mark


class _Line(BaseModel):
    model_config = ConfigDict(extra="ignore")

    f: int = Field(strict=True)
    mark: str | None = None
    set: dict[str, JsonValue] = Field(default_factory=dict)
    gone: list[str] = Field(default_factory=list, alias="del")
    sig: list[tuple[int, str, list[JsonValue]]] = Field(default_factory=list)
    dflt: dict[str, JsonValue] = Field(default_factory=dict)


@dataclass(frozen=True)
class Emission:
    """A signal an autoload's script declares, as it fired."""

    frame: int
    name: str
    args: tuple[JsonValue, ...]


@dataclass(frozen=True)
class Sample:
    frame: int
    changed: Mapping[str, JsonValue] = field(default_factory=dict)
    gone: tuple[str, ...] = ()
    signals: tuple[Emission, ...] = ()
    mark: str | None = None


@dataclass(frozen=True)
class Trace:
    samples: tuple[Sample, ...] = ()
    # "<Class>.<property>" -> the default the observer did not write (core/twin/defaults.py).
    defaults: Mapping[str, JsonValue] = field(default_factory=dict)

    @property
    def end(self) -> int:
        """The last frame the observer saw."""
        return self.samples[-1].frame if self.samples else 0

    def segments(self) -> dict[str, Segment]:
        """One segment per finished test of a marked trace, by the test's name."""
        out: dict[str, Segment] = {}
        state: dict[str, JsonValue] = {}
        name: str | None = None
        origin = 0
        start: dict[str, JsonValue] = {}
        inside: list[Sample] = []
        for sample in self.samples:
            closes = sample.mark is not None and sample.mark.startswith(END_MARK)
            notes = {k: v for k, v in sample.changed.items() if k.startswith(NOTE_PREFIX)}
            if name is not None and (sample.mark is None or closes):
                inside.append(_shifted(_without(sample, notes), origin))
            state.update(sample.changed)
            for key in sample.gone:
                state.pop(key, None)
            if sample.mark is None:
                continue
            if sample.mark.startswith(START_MARK):
                name, origin = sample.mark[len(START_MARK) :], sample.frame
                start, inside = dict(state), []
            elif closes and name is not None:
                status = sample.mark[len(END_MARK) :]
                inner = Trace(tuple(inside), defaults=self.defaults)
                out[name] = Segment(status, start, inner, notes)
                name = None
        return out


@dataclass(frozen=True)
class Segment:
    """One test of a marked trace: frames count from its start."""

    status: str
    start: Mapping[str, JsonValue]  # everything set before the test began
    trace: Trace
    # What the test's end mark carried (``note.*``, e.g. what its asserts looked at):
    # values of the test as a whole, whatever frame it ended on.
    notes: Mapping[str, JsonValue] = field(default_factory=dict)


def parse_trace(text: str) -> Trace:
    samples: list[Sample] = []
    defaults: dict[str, JsonValue] = {}
    for raw in text.splitlines():
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if not isinstance(data, dict):
            continue
        try:
            line = _Line.model_validate(data)
        except ValidationError:
            continue
        defaults.update(line.dflt)
        samples.append(
            Sample(
                frame=line.f,
                changed=line.set,
                gone=tuple(line.gone),
                signals=tuple(Emission(frame, name, tuple(args)) for frame, name, args in line.sig),
                mark=line.mark,
            )
        )
    return Trace(tuple(samples), defaults)


def _without(sample: Sample, notes: Mapping[str, JsonValue]) -> Sample:
    if not notes:
        return sample
    changed = {key: value for key, value in sample.changed.items() if key not in notes}
    gone = tuple(key for key in sample.gone if not key.startswith(NOTE_PREFIX))
    return Sample(sample.frame, changed, gone, sample.signals, sample.mark)


def _shifted(sample: Sample, origin: int) -> Sample:
    signals = tuple(Emission(s.frame - origin, s.name, s.args) for s in sample.signals)
    return Sample(sample.frame - origin, sample.changed, sample.gone, signals, sample.mark)
