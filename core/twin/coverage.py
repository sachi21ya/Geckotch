"""How many of the keys the base wrote are left out as noise (r2-base).

A twin table with no strong difference says little if most of what the observer read
was dropped as noise first. This counts what was there to compare: the keys of the
base's reference pass, each counted once in its general form (``node.cloud#*.t``),
and how many of them the noise mask leaves out in every run they appear in. A key
that is noise in one run only is still compared in the others, so it counts as
compared. Nothing here changes what is judged.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from core.i18n import Msg, t
from core.twin.compare import SIGNAL_PREFIX, NoiseMask, generalize
from core.twin.trace import Segment, Trace

type _Unit = Trace | Segment


@dataclass(frozen=True)
class KeyCount:
    observed: int  # keys the base's runs wrote, in general form
    noise: int  # of those, left out as noise in every run they appear in

    @property
    def compared(self) -> int:
        return self.observed - self.noise

    @property
    def noise_ratio(self) -> float | None:
        return self.noise / self.observed if self.observed else None


def count_keys(
    units: Mapping[str, _Unit], mask: NoiseMask, skipped: Iterable[str] = ()
) -> KeyCount:
    """Count the keys of ``units`` (run id -> what it wrote) and the noise among them.

    ``skipped`` runs are not judged at all (the base does not repeat them): everything
    they wrote is left out.
    """
    not_judged = frozenset(skipped)
    compared: set[str] = set()
    observed: set[str] = set()
    for run, unit in units.items():
        for key in _keys(unit):
            general = generalize(key)
            observed.add(general)
            if run not in not_judged and not mask.covers(run, key):
                compared.add(general)
    return KeyCount(observed=len(observed), noise=len(observed - compared))


def _keys(unit: _Unit) -> Iterable[str]:
    if isinstance(unit, Segment):
        yield from unit.start
        yield from unit.notes
        unit = unit.trace
    for sample in unit.samples:
        yield from sample.changed
        yield from sample.gone
        for emission in sample.signals:
            yield SIGNAL_PREFIX + emission.name


def keys_line(keys: KeyCount) -> str:
    """The table's line: what was compared, out of what, and the share left out."""
    ratio = keys.noise_ratio
    return t(
        Msg.TWIN_KEYS,
        compared=keys.compared,
        observed=keys.observed,
        noise=keys.noise,
        ratio="-" if ratio is None else f"{ratio * 100:.1f}",
    )


def keys_json(keys: KeyCount | None) -> dict[str, object] | None:
    if keys is None:
        return None
    ratio = keys.noise_ratio
    return {
        "observed": keys.observed,
        "noise": keys.noise,
        "compared": keys.compared,
        "noise_ratio": None if ratio is None else round(ratio, 4),
    }
