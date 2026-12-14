"""The echo of a declared text (ADR-0025).

When a change replaces one text by another and nothing else (core/twin/change.py), what
it should do is known without knowing the game: wherever the base showed or held the
old text, the changed version shows or holds the new one. This module rewrites a run of
the base accordingly. Compared with that echo instead of the base, a changed version
that only did what its diff says shows no difference; a text that turned out to be
something else (a lookup key, a node's name, a format) still does.

The same words may be written in more than one place, and the diff changes one of them.
A run cannot tell which place a text on show came from, so on show the old and the new
text count as one: where the base showed the old text, the changed version shows the
old or the new one, as many times. The new text where nothing was shown, or the old one
gone with nothing in its place, is still a difference.

Only keys that differ between the two runs are rewritten, so a text that is the same in
both versions is never made to differ. A text with placeholders (``Score: %d``,
``Hello, {name}!``) is matched around what the game filled in.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping, Sequence

from core.model import JsonValue
from core.twin.compare import SIGNAL_PREFIX
from core.twin.trace import Emission, Sample, Segment, Trace

SHOWS_PREFIX = "ui.shows."  # one key per text on show (godot_addon/twin/observer.gd)
MAX_TEXT_KEY = 160  # the observer cuts a longer text here and adds a hash of all of it
_CUT = "…"
_CUT_TAIL = re.compile(_CUT + r"\d+$")
_DIGITS = re.compile(r"\d+")
# What a game fills in at run time: printf-style and brace placeholders.
_PLACEHOLDER = re.compile(r"%[-+ 0#]*\d*(?:\.\d+)?[sdifcvxXoeEgG]|\{\w*\}")

type _Unit = Trace | Segment
type _Pairs = Sequence[tuple[str, str]]


class _Rule:
    """One declared text: how to turn what the base shows into what the change wrote."""

    def __init__(self, old: str, new: str) -> None:
        self._old, self._new = old, new
        self._parts = _PLACEHOLDER.split(new)
        holes = len(_PLACEHOLDER.findall(old))
        fixed = _PLACEHOLDER.split(old)
        self._pattern: re.Pattern[str] | None = None
        if holes and holes == len(self._parts) - 1 and any(fixed):
            self._pattern = re.compile("(.+?)".join(re.escape(part) for part in fixed), re.DOTALL)
        self.usable = bool(old) and old != new and (holes == 0 or self._pattern is not None)

    def apply(self, text: str) -> str:
        if self._pattern is None:
            return text.replace(self._old, self._new)
        return self._pattern.sub(self._filled, text)

    def _filled(self, match: re.Match[str]) -> str:
        out = [self._parts[0]]
        for index, part in enumerate(self._parts[1:], 1):
            out += [match.group(index), part]
        return "".join(out)


def _rules(pairs: _Pairs, *, shown: bool) -> list[_Rule]:
    """The usable rules; ``shown``: for texts as the observer names them."""
    rules = [
        _Rule(as_shown(old), as_shown(new)) if shown else _Rule(old, new) for old, new in pairs
    ]
    return [rule for rule in rules if rule.usable]


def echo_pair(
    base: _Unit, other: _Unit, texts: _Pairs, keys: Collection[str]
) -> tuple[_Unit, _Unit]:
    """``base`` as the declared ``texts`` (old, new) say the changed version shows it.

    ``keys`` are the keys the two runs differ on. ``other`` comes back with the hash
    taken off the cut texts the echo foretold, since the hash of a text that is not
    known to its end cannot be foretold.
    """
    pairs = [(old, new) for old, new in texts if old and old != new]
    if not _rules(pairs, shown=False):
        return base, other
    wanted = frozenset(keys)
    ours = _foretellings(base, pairs, wanted)
    # The same words may be written in a place the change did not touch: there the
    # changed version goes on showing the old text, and that is what its diff says too.
    theirs = _foretellings(other, pairs, wanted)
    cut = {new for new in (*ours.values(), *theirs.values()) if new.endswith(_CUT)}
    bare = {key: _CUT_TAIL.sub(_CUT, key) for key in _shows(other) - theirs.keys()}
    bare = {key: new for key, new in bare.items() if new != key and new in cut}
    return (
        _rewritten(base, ours, pairs, wanted),
        _rewritten(other, {**theirs, **bare}, (), frozenset()),
    )


def as_shown(text: str) -> str:
    """A text as the observer names it (before cutting): one line, digits hidden."""
    return _DIGITS.sub("#", text.strip().replace("\n", " "))


def _foretold(key: str, pairs: _Pairs) -> str:
    """The key of the text on show once the old texts in it are the new ones."""
    text = key[len(SHOWS_PREFIX) :]
    tail = _CUT_TAIL.search(text)
    seen = text[: tail.start()] if tail else text
    said = seen
    for rule in _rules(pairs, shown=True):
        said = rule.apply(said)
    if said == seen:
        return key
    if len(said) > MAX_TEXT_KEY or (tail and len(said) == MAX_TEXT_KEY):
        return SHOWS_PREFIX + said[:MAX_TEXT_KEY] + _CUT
    # A text that was cut and got shorter: how it goes on after the cut is not known.
    return key if tail else SHOWS_PREFIX + said


def _foretellings(unit: _Unit, pairs: _Pairs, keys: frozenset[str]) -> dict[str, str]:
    """For each text on show in ``unit`` that holds an old text: the key it becomes."""
    renames = {key: _foretold(key, pairs) for key in _shows(unit) & keys}
    return {key: new for key, new in renames.items() if new != key}


class _Merge:
    """Texts on show that count as one text: its count is the sum of theirs.

    Walks a run sample by sample, since a count that changes is written without the
    counts that stay.
    """

    def __init__(self, renames: Mapping[str, str]) -> None:
        self._target = {**renames, **{new: new for new in renames.values()}}
        self._held: dict[str, JsonValue] = {}  # what each of the texts shows now
        self._shown: dict[str, JsonValue] = {}  # what the one text shows now

    def step(
        self, changed: Mapping[str, JsonValue], gone: Sequence[str]
    ) -> tuple[dict[str, JsonValue], tuple[str, ...]]:
        """One sample (or what held before a run) with the one text in place of them all."""
        out: dict[str, JsonValue] = {}
        left: list[str] = []
        touched: set[str] = set()
        for key, value in changed.items():
            if key in self._target:
                self._held[key] = value
                touched.add(self._target[key])
            else:
                out[key] = value
        for key in gone:  # after what changed, as a run is read (core/twin/compare.py)
            if key in self._target:
                self._held.pop(key, None)
                touched.add(self._target[key])
            else:
                left.append(key)
        for target in sorted(touched):
            parts = [
                self._held[key]
                for key, into in self._target.items()
                if into == target and key in self._held
            ]
            if not parts:
                if self._shown.pop(target, None) is not None:
                    left.append(target)
                continue
            total = _together(parts)
            if self._shown.get(target) != total:
                self._shown[target] = total
                out[target] = total
        return out, tuple(left)


def _together(parts: Sequence[JsonValue]) -> JsonValue:
    """The count of a text shown in several places; of anything else, the first."""
    total = 0
    for part in parts:
        if isinstance(part, bool) or not isinstance(part, int):
            return parts[0]
        total += part
    return total


def _shows(unit: _Unit) -> set[str]:
    trace = unit.trace if isinstance(unit, Segment) else unit
    found = {key for sample in trace.samples for key in sample.changed if _is_shown(key)}
    if isinstance(unit, Segment):
        found |= {key for key in unit.start if _is_shown(key)}
    return found


def _is_shown(key: str) -> bool:
    return key.startswith(SHOWS_PREFIX)


def _rewritten(
    unit: _Unit, renames: Mapping[str, str], pairs: _Pairs, keys: frozenset[str]
) -> _Unit:
    if not renames and not pairs:
        return unit
    merge = _Merge(renames)
    if isinstance(unit, Segment):
        start, _ = merge.step(_valued(unit.start, pairs, keys), ())
        trace = _trace(unit.trace, merge, pairs, keys)
        return Segment(unit.status, start, trace, _valued(unit.notes, pairs, keys))
    return _trace(unit, merge, pairs, keys)


def _trace(trace: Trace, merge: _Merge, pairs: _Pairs, keys: frozenset[str]) -> Trace:
    samples: list[Sample] = []
    for sample in trace.samples:
        changed, gone = merge.step(_valued(sample.changed, pairs, keys), sample.gone)
        signals = tuple(_emission(emission, pairs, keys) for emission in sample.signals)
        samples.append(Sample(sample.frame, changed, gone, signals, sample.mark))
    return Trace(tuple(samples))


def _valued(
    state: Mapping[str, JsonValue], pairs: _Pairs, keys: frozenset[str]
) -> Mapping[str, JsonValue]:
    """``state`` with the declared texts replaced in what the ``keys`` hold."""
    if not pairs:
        return state
    return {
        key: _replaced(value, pairs) if key in keys and not _is_shown(key) else value
        for key, value in state.items()
    }


def _emission(emission: Emission, pairs: _Pairs, keys: frozenset[str]) -> Emission:
    if SIGNAL_PREFIX + emission.name not in keys:
        return emission
    args = tuple(_replaced(arg, pairs) for arg in emission.args)
    return Emission(emission.frame, emission.name, args)


def _replaced(value: JsonValue, pairs: _Pairs) -> JsonValue:
    if isinstance(value, str):
        for rule in _rules(pairs, shown=False):
            value = rule.apply(value)
        return value
    if isinstance(value, list):
        return [_replaced(item, pairs) for item in value]
    if isinstance(value, dict):
        return {key: _replaced(item, pairs) for key, item in value.items()}
    return value
