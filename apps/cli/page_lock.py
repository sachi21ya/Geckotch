"""The page's runs under this PC's measuring lock (PM 11/27, rc7, ADR-0090 addendum).

``held(state_file, owner, lock)`` wraps a background run: with a lock (NIGHTPLAY_LOCK_DIR,
adapters/host_system/measure_lock.py) the run waits its turn and holds the lock while it
runs Godot; while it waits, ``<state>.wait`` says for whom, so the page can say it waits
for another measurement rather than that it runs. Without a lock nothing changes.

Its ticket says how long it will hold the lock (rc12, PM 11/28), as lock-take.sh's tickets do:
the minutes the last run beside the same state held it (``<state>.minutes``), 15 when there
was none, and no minutes when the last one held it longer than 15 (a long ticket, as before).
Without minutes the page's check waited 18 minutes behind short tickets (rc11 2D dry run).
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager, nullcontext
from pathlib import Path

from core.ports import MeasureLockPort

WAIT_SUFFIX = ".wait"
MINUTES_SUFFIX = ".minutes"
FIRST_MINUTES = 15  # no run before: about a check's time at most
LONGEST_SHORT = 15  # the last run held it longer: a long ticket, as before


@contextmanager
def held(
    state_file: Path,
    owner: str,
    lock: MeasureLockPort | None,
    *,
    clock: Callable[[], float] = time.monotonic,
) -> Iterator[None]:
    if lock is None:
        with nullcontext():
            yield
        return
    wait = state_file.with_name(state_file.name + WAIT_SUFFIX)
    kept = state_file.with_name(state_file.name + MINUTES_SUFFIX)

    def waiting(holder: str) -> None:
        wait.write_text((holder or "-") + "\n", encoding="utf-8")

    try:
        with lock.hold(owner, waiting=waiting, minutes=_minutes(kept)):
            wait.unlink(missing_ok=True)
            began = clock()
            try:
                yield
            finally:
                held_for = max(1, math.ceil((clock() - began) / 60))
                kept.write_text(f"{held_for}\n", encoding="utf-8")
    finally:
        wait.unlink(missing_ok=True)


def _minutes(kept: Path) -> int | None:
    """What the ticket says: the last run's minutes, 15 without one, None past 15."""
    try:
        last = max(1, int(kept.read_text(encoding="utf-8").strip()))
    except (OSError, ValueError):
        return FIRST_MINUTES
    return last if last <= LONGEST_SHORT else None


def waiting_for(state_file: Path) -> str | None:
    """Whom the run beside ``state_file`` waits for, or None when it does not wait."""
    try:
        return state_file.with_name(state_file.name + WAIT_SUFFIX).read_text(
            encoding="utf-8").strip()  # fmt: skip
    except OSError:
        return None


__all__ = ["MINUTES_SUFFIX", "WAIT_SUFFIX", "held", "waiting_for"]
