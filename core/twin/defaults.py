"""Engine properties left at their default are not written; comparing puts them back (ADR-0027).

The observer reads, for every node, the properties the engine would store with a scene.
Nearly all of them hold the default of their class, so it writes only the others, plus
one key that says the node is there and of which class (``eng.<path>#<i>``), and once
per class and property the default it compared with (``dflt`` in the trace).

Two runs are compared key by key, and a key one run does not have is "not there". For
these keys that would be wrong: a light the base left at the default and the branch
dimmed is another amount, not something new. So before two runs are compared, each gets
the default written out wherever its node is there and the key is not, for the engine
keys either of them wrote. Everything after that reads the runs as if nothing had been
skipped.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence

from core.model import JsonValue
from core.twin.trace import Sample, Segment, Trace

ENGINE_PREFIX = "eng."
_PROPERTY = re.compile(r"^(eng\..*#\d+)\.([^.]+)$")  # (the node's key, the property)
_NO_DEFAULT = object()

type Unit = Trace | Segment


def restore(base: Unit, other: Unit) -> tuple[Unit, Unit]:
    """Both runs with the skipped defaults written out, for the engine keys either wrote."""
    defaults = {**_defaults(base), **_defaults(other)}
    if not defaults:
        return base, other
    by_node: dict[str, list[tuple[str, str]]] = {}
    for key in sorted(_properties(base) | _properties(other)):
        found = _PROPERTY.match(key)
        assert found is not None
        by_node.setdefault(found[1], []).append((key, found[2]))
    if not by_node:
        return base, other
    return _filled(base, by_node, defaults), _filled(other, by_node, defaults)


def _defaults(unit: Unit) -> Mapping[str, JsonValue]:
    return unit.trace.defaults if isinstance(unit, Segment) else unit.defaults


def _properties(unit: Unit) -> set[str]:
    keys: set[str] = set()
    if isinstance(unit, Segment):
        keys.update(key for key in unit.start if _is_property(key))
        unit = unit.trace
    for sample in unit.samples:
        keys.update(key for key in sample.changed if _is_property(key))
    return keys


def _is_property(key: str) -> bool:
    return key.startswith(ENGINE_PREFIX) and _PROPERTY.match(key) is not None


def _filled(
    unit: Unit, by_node: Mapping[str, list[tuple[str, str]]], defaults: Mapping[str, JsonValue]
) -> Unit:
    filler = _Filler(by_node, defaults)
    if isinstance(unit, Segment):
        start, _ = filler.step(unit.start, ())
        return Segment(unit.status, start, _trace(unit.trace, filler), unit.notes)
    return _trace(unit, filler)


def _trace(trace: Trace, filler: _Filler) -> Trace:
    samples: list[Sample] = []
    for sample in trace.samples:
        if not any(filler.watches(key) for key in (*sample.changed, *sample.gone)):
            samples.append(sample)
            continue
        changed, gone = filler.step(sample.changed, sample.gone)
        samples.append(Sample(sample.frame, changed, gone, sample.signals, sample.mark))
    return Trace(tuple(samples), trace.defaults)


class _Filler:
    """Follows one run: which nodes are there, and which of the keys it shows."""

    def __init__(
        self, by_node: Mapping[str, list[tuple[str, str]]], defaults: Mapping[str, JsonValue]
    ) -> None:
        self._by_node = by_node
        self._defaults = defaults
        self._node_of = {key: node for node, keys in by_node.items() for key, _ in keys}
        self._classes: dict[str, JsonValue] = {}  # the nodes that are there
        self._written: set[str] = set()  # keys the run itself holds (not the default)
        self._shown: set[str] = set()  # keys the filled run holds

    def watches(self, key: str) -> bool:
        return key in self._by_node or key in self._node_of

    def step(
        self, changed: Mapping[str, JsonValue], gone: Sequence[str]
    ) -> tuple[dict[str, JsonValue], tuple[str, ...]]:
        """One sample (or what held at the start) with the defaults written out."""
        nodes = self._apply(changed, gone)
        out = dict(changed)
        # Sets, not the lists themselves: a scene's first sample holds tens of thousands
        # of keys, and this runs for every pair of runs.
        was_gone = set(gone)
        back: set[str] = set()  # keys that are gone in the run but hold the default here
        more: list[str] = []  # keys that are gone here only
        for node in sorted(nodes):
            cls = self._classes.get(node)
            for key, name in self._by_node[node]:
                if key in self._written:
                    self._shown.add(key)
                    continue
                default = self._default(cls, name)
                if default is _NO_DEFAULT:
                    if key in self._shown and key not in was_gone:
                        more.append(key)
                    self._shown.discard(key)
                    continue
                if key not in self._shown or key in was_gone or node in changed:
                    out[key] = default  # type: ignore[assignment]
                    back.add(key)
                self._shown.add(key)
        if not back and not more:
            return out, tuple(gone)
        return out, (*(key for key in gone if key not in back), *more)

    def _apply(self, changed: Mapping[str, JsonValue], gone: Iterable[str]) -> set[str]:
        """Take the sample in; the nodes whose keys it touched."""
        nodes: set[str] = set()
        for key in gone:
            if key in self._by_node:
                self._classes.pop(key, None)
                nodes.add(key)
            elif key in self._node_of:
                self._written.discard(key)
                nodes.add(self._node_of[key])
        for key, value in changed.items():
            if key in self._by_node:
                self._classes[key] = value
                nodes.add(key)
            elif key in self._node_of:
                self._written.add(key)
                nodes.add(self._node_of[key])
        return nodes

    def _default(self, cls: JsonValue | None, name: str) -> object:
        if not isinstance(cls, str):
            return _NO_DEFAULT  # the node is not there
        return self._defaults.get(f"{cls}.{name}", _NO_DEFAULT)
