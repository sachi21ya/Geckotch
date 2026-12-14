"""Delta debugging (Zeller's ddmin): the smallest list of moves that still fails.

``fails`` tests several candidates at once, so a caller can run them in parallel.
The result is 1-minimal: removing any one of its items makes the failure go away
(as far as the test can tell).
"""

from __future__ import annotations

from collections.abc import Callable, Sequence

type BatchTest[T] = Callable[[list[list[T]]], list[bool]]


def ddmin[T](items: Sequence[T], fails: BatchTest[T]) -> list[T]:
    current = list(items)
    if fails([[]])[0]:
        return []
    granularity = 2
    while len(current) >= 2:
        chunks = _split(current, granularity)
        subsets = [chunk for chunk in chunks if chunk]
        hit = _first(fails(subsets))
        if hit is not None:
            current, granularity = subsets[hit], 2
            continue
        if granularity > 2:
            complements = [_without(current, chunk) for chunk in subsets]
            hit = _first(fails(complements))
            if hit is not None:
                current, granularity = complements[hit], max(granularity - 1, 2)
                continue
        if granularity >= len(current):
            break
        granularity = min(granularity * 2, len(current))
    return current


def _split[T](items: list[T], parts: int) -> list[list[T]]:
    size, extra = divmod(len(items), parts)
    out, start = [], 0
    for index in range(parts):
        end = start + size + (1 if index < extra else 0)
        out.append(items[start:end])
        start = end
    return out


def _without[T](items: list[T], removed: list[T]) -> list[T]:
    gone = list(removed)
    out = []
    for item in items:
        if gone and item == gone[0]:
            gone.pop(0)
            continue
        out.append(item)
    return out


def _first(results: list[bool]) -> int | None:
    return next((index for index, failed in enumerate(results) if failed), None)
