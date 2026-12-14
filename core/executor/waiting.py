"""The one condition wait of NightPlay (ADR-0002). Nothing else in core sleeps."""

from __future__ import annotations

from collections.abc import Callable

from core.ports import ClockPort


def wait_until(
    clock: ClockPort, condition: Callable[[], bool], deadline: float, interval_s: float
) -> bool:
    """Poll ``condition`` until it holds or the monotonic ``deadline`` passes.

    The condition is always checked at least once, even when the deadline has passed.
    """
    while True:
        if condition():
            return True
        remaining = deadline - clock.monotonic()
        if remaining <= 0:
            return False
        clock.sleep(min(interval_s, remaining))
