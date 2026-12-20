"""Differences set apart from what is found, in Unity's D (ADR-0161 addendum 23): the game's
log lines a test took as values, and the values and failures of a test in whose run Unity said
Object.Destroy may not be called from edit mode (core/unity/noise.py). They are not counted:
each run's judgement keeps the rest, and says these beside it."""

from __future__ import annotations

from dataclasses import replace

from core.observe import ObservedVerdict
from core.unity.noise import Noise

KEPT = 50  # values of each kind written per run


def set_aside(
    verdict: ObservedVerdict, noise: Noise | None
) -> tuple[ObservedVerdict, dict[str, object]]:
    """The verdict without the noise's differences and failures, and what was set apart: each
    kind's ``[key, before, after]`` and the edit mode tests that failed. No noise: as it is."""
    if noise is None:
        return verdict, {}
    kinds = {d: noise.kind(d.key) for d in verdict.differences}
    failed = [name for name in verdict.failed if name in noise.editmode_tests]
    kept = replace(verdict, differences=tuple(d for d in verdict.differences if not kinds[d]),
                   failed=tuple(name for name in verdict.failed if name not in failed))  # fmt: skip
    rows = {kind: [[d.key, d.base, d.branch] for d in verdict.differences if kinds[d] == kind]
            for kind in ("logs", "editmode")}  # fmt: skip
    return kept, {
        "log_values": rows["logs"][:KEPT],
        "editmode_values": rows["editmode"][:KEPT],
        "editmode_failed": failed,
    }
