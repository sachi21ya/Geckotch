"""The speed switch (ADR-0134): a game whose AI tests show the same values sped up may run them
with ``--fixed-fps 60 --disable-vsync`` (nightplay.yaml's ``godot.fast``, off by default).

``nightplay fast-check`` decides it: the tests at one commit twice at normal speed, then 2 or
more times sped up, one run after the other. The OBSERVE lines less the game's wavering keys are
compared by their sha1. The same only when every sped-up run is: one sped-up run of two once
swapped two items of a list (2883, fsg), and four runs of the same game did not (2890).
"""

from __future__ import annotations

import hashlib
from collections.abc import Collection, Sequence
from enum import StrEnum

FAST_ARGS = ("--fixed-fps", "60", "--disable-vsync")  # as measured (2881, 2890), nothing else
NORMAL_RUNS = 2  # one normal run cannot tell a wavering game from a speed that changes it
FAST_RUNS = 4  # the default: 2890 ran fsg sped up 4 times
MIN_FAST_RUNS = 2  # one sped-up run that agreed decides nothing (2883)
UNSTEADY = "unsteady.txt"  # the game's keys that ever wavered in a base (ADR-0115)
UNSTEADY_FAST = "unsteady-fast.txt"  # the same, sped up: a sped-up base's keys stay apart


class FastVerdict(StrEnum):
    SAME = "same"
    DIFFERS = "differs"  # a sped-up run showed other values
    WAVERS = "wavers"  # the normal runs differ: the speed cannot be told apart
    NO_LOG = "no_log"  # a run left no log


def unsteady_name(*, fast: bool) -> str:
    return UNSTEADY_FAST if fast else UNSTEADY


def observed_lines(log: str, wavering: Collection[str]) -> list[str]:
    out = []
    for line in log.splitlines():
        parts = line.split("\t")
        if parts[0] == "OBSERVE" and len(parts) > 1 and parts[1] not in wavering:
            out.append(line)
    return out


def line_sha(lines: Sequence[str]) -> str:
    return hashlib.sha1("\n".join(lines).encode("utf-8")).hexdigest()[:8]


def decide(normal: Sequence[str | None], fast: Sequence[str | None]) -> FastVerdict:
    if None in normal or None in fast:
        return FastVerdict.NO_LOG
    if len(set(normal)) > 1:
        return FastVerdict.WAVERS
    return FastVerdict.SAME if set(fast) <= set(normal) else FastVerdict.DIFFERS


def differing_keys(normal: Sequence[str], fast: Sequence[str]) -> list[str]:
    """The keys whose values differ between two runs' observed lines, in the order they came
    (normal's first): the tester reads them and decides (PM 12/03); none is left out here."""
    before, after = _values(normal), _values(fast)
    return [k for k in dict.fromkeys([*before, *after]) if before.get(k) != after.get(k)]


def _values(lines: Sequence[str]) -> dict[str, list[str]]:
    said: dict[str, list[str]] = {}
    for line in lines:
        parts = line.split("\t")
        said.setdefault(parts[1], []).append("\t".join(parts[2:]))
    return said


def differing(normal: Sequence[str | None], fast: Sequence[str | None]) -> int:
    """How many sped-up runs showed other values than the normal runs."""
    return sum(1 for sha in fast if sha is not None and sha not in normal)
