"""Bisecting a chain with an oracle (ADR-0067).

Index 0 is the base, ``size`` the tip. The oracle says whether the failure shows at an
index (None: that version could not be played). Both ends are asked first; then the first
index that shows it is found by halving (three times for eight commits). It assumes that
once the failure shows, every later version shows it too.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum


class Stop(Enum):
    TIP_CLEAN = "tip_clean"  # the tip does not show the failure
    BASE_FAILS = "base_fails"  # the base shows it already
    UNPLAYABLE = "unplayable"  # a version could not be played


@dataclass(frozen=True)
class Step:
    index: int
    reproduced: bool | None


@dataclass(frozen=True)
class Bisection:
    steps: tuple[Step, ...]
    found: int | None  # the first index that shows the failure
    stop: Stop | None


def bisect(size: int, reproduces: Callable[[int], bool | None]) -> Bisection:
    steps: list[Step] = []

    def ask(index: int) -> bool | None:
        answer = reproduces(index)
        steps.append(Step(index, answer))
        return answer

    tip = ask(size)
    if tip is None:
        return Bisection(tuple(steps), None, Stop.UNPLAYABLE)
    if not tip:
        return Bisection(tuple(steps), None, Stop.TIP_CLEAN)
    base = ask(0)
    if base is None:
        return Bisection(tuple(steps), None, Stop.UNPLAYABLE)
    if base:
        return Bisection(tuple(steps), None, Stop.BASE_FAILS)
    clean, failing = 0, size
    while failing - clean > 1:
        middle = (clean + failing) // 2
        answer = ask(middle)
        if answer is None:
            return Bisection(tuple(steps), None, Stop.UNPLAYABLE)
        if answer:
            failing = middle
        else:
            clean = middle
    return Bisection(tuple(steps), failing, None)
