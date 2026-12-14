"""Executor settings. Later read from nightplay.yaml; defaults agreed in T0-6 (Q2, Q3)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ExecutorSettings:
    poll_interval_s: float = 0.1
    launch_timeout_s: float = 60.0  # launch and probe readiness; outside total_s (Q2)
    max_interrupts_per_step: int = 3  # B4
    swipe_target_ratio: float = 0.6  # of the target's height or width (Q3)
    swipe_screen_ratio: float = 0.5  # of the screen's height or width, without a target
