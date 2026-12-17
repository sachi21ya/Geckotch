"""The kind of one differing value (ADR-0158), as the in-house trial sorted them,
with true <-> false as red 4. The first rule that holds, before -> after:

- R1 out of range: one side is null (or <null>, <Freed Object>) and the other is not; the
  after value is NaN or infinite while the before value is not; |after| >= 1e9 > |before|.
- R2 an order of magnitude: two finite numbers of opposite signs; both nonzero and the larger
  at least 10 times the smaller; one 0 and the other's size at least 10.
- R3 appeared or gone: the after run no longer shows it; one side is "", [] or {} and the other
  is not; a count (<size>) between 0 and not 0.
- R4 true <-> false.
- small: two numbers, none of the above. other: the rest (strings, colours).

Red values (R1-R4) were bugs in about 75-80% of the changes D told about, on three sets."""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from typing import Literal

Kind = Literal["R1", "R2", "R3", "R4", "small", "other"]
RED: tuple[Kind, ...] = ("R1", "R2", "R3", "R4")
NULLS = frozenset({"null", '"<null>"', "<null>", '"<Freed Object>"', "<Freed Object>"})
EMPTY = frozenset({'""', "[]", "{}", ""})
LARGE = 1e9
TIMES = 10


def number(text: str | None) -> float | None:
    """The number a value's text stands for, NaN and infinity included; None for the rest."""
    if text is None:
        return None
    bare = text.strip().strip('"')
    try:
        return float(bare if bare.lower() in ("nan", "inf", "-inf") else text.strip())
    except ValueError:
        return None


def kind(key: str, before: str, after: str | None) -> Kind:
    x, y = number(before), number(after)
    if after is not None:
        if (before in NULLS) != (after in NULLS):
            return "R1"
        if y is not None and not math.isfinite(y) and not (x is not None and not math.isfinite(x)):
            return "R1"
        if y is not None and x is not None and math.isfinite(x) and abs(y) >= LARGE > abs(x):
            return "R1"
        if x is not None and y is not None and math.isfinite(x) and math.isfinite(y):
            if x * y < 0:
                return "R2"
            if x and y and max(abs(x), abs(y)) >= TIMES * min(abs(x), abs(y)):
                return "R2"
            if (x == 0) != (y == 0) and max(abs(x), abs(y)) >= TIMES:
                return "R2"
    if after is None or (before in EMPTY) != (after in EMPTY):
        return "R3"
    if "<size>" in key and x is not None and y is not None and (x == 0) != (y == 0):
        return "R3"
    if x is not None and y is not None:
        return "small"
    return "R4" if {before, after} == {"true", "false"} else "other"


def red_first(
    values: Iterable[Sequence[str | None]],
) -> list[tuple[str, str, str | None, Kind]]:
    """(key, before, after, kind) of each value, red ones first, each side in its own order."""
    kinds = [(str(v[0]), str(v[1]), v[2], kind(str(v[0]), str(v[1]), v[2])) for v in values]
    return [v for v in kinds if v[3] in RED] + [v for v in kinds if v[3] not in RED]
