"""The real clock. The only module allowed to call time.sleep (ADR-0002)."""

from __future__ import annotations

import time
from datetime import UTC, datetime


class SystemClock:
    def monotonic(self) -> float:
        # perf_counter is monotonic everywhere; time.monotonic ticks only every 15.6 ms
        # on Windows with Python 3.12, too coarse for step timeouts.
        return time.perf_counter()

    def now(self) -> datetime:
        return datetime.now(UTC)

    def sleep(self, seconds: float) -> None:
        if seconds < 0:
            raise ValueError(f"cannot sleep for a negative duration: {seconds}")
        time.sleep(seconds)
