"""The order of a G2 chain: seven harmless changes and one bug, drawn by a seed (ADR-0067).

At least one harmless change that changes what the play means (walk speed, tension rate,
pay, lock confirmation) goes before the bug: G2 asks whether the bisection still holds
when the replayed play crosses such a version.
"""

from __future__ import annotations

import random
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from pathlib import Path

HARMLESS = 7


class ChainError(ValueError):
    """The material cannot make a chain of this shape; the message says why."""


def short(ref: str) -> str:
    """``benign/walk-speed`` -> ``walk-speed``."""
    return ref.rsplit("/", 1)[-1]


def pick_chain(
    pool: Sequence[str], bug: str, *, seed: int, meaning: Collection[str]
) -> tuple[str, ...]:
    """The eight refs of the chain in order, the base not included."""
    harmless = sorted(set(pool))
    if len(harmless) < HARMLESS:
        raise ChainError(f"{len(harmless)} harmless changes given, {HARMLESS} needed")
    named = [ref for ref in harmless if short(ref) in meaning]
    if not named:
        raise ChainError(f"none of {sorted(meaning)} is among the harmless changes")
    draw = random.Random(f"geckotch-bisect:{seed}")
    chosen = draw.sample(harmless, HARMLESS)
    if not any(short(ref) in meaning for ref in chosen):
        chosen[-1] = draw.choice(named)
    order = [*chosen, bug]
    draw.shuffle(order)
    first = next(i for i, ref in enumerate(order) if short(ref) in meaning)
    at = order.index(bug)
    if at < first:
        order.pop(at)  # the named change is now at first - 1
        order.insert(draw.randint(first, len(order)), bug)
    return tuple(order)


@dataclass(frozen=True)
class ChainSource:
    """One change of the chain: a one-commit branch ``ref`` of ``repository``."""

    name: str
    repository: Path
    ref: str
