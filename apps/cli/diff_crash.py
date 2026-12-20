"""Unity's test runs that crashed natively before any test started (ADR-0161 addendum 17), read
from the lines the adapter leaves in each run's log (adapters/tests_ai/unity.py): how many were
run once more, and which crashed the second time too."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

from core.loop.codes import CRASHED, RETRIED

GATE = "gate"  # the gate's run, among the runs' names (before-1, after-2)
GATE_LOG = "gate-run.log"


@dataclass(frozen=True)
class Crashes:
    retries: int  # runs run once more
    crashed: tuple[str, ...]  # runs that crashed both times, by name


def crashes(logs: Mapping[str, str]) -> Crashes:
    """``logs``: each run's name and its log's text."""
    marked = {name: text.splitlines() for name, text in logs.items()}
    return Crashes(sum(RETRIED in lines for lines in marked.values()),
                   tuple(name for name, lines in marked.items() if CRASHED in lines))  # fmt: skip


def gate_logs(writers: Iterable[Path]) -> dict[str, str]:
    """The gate runs' logs of the writers that ran, by writer (the last is the gate that counts)."""
    found = {w.name: w / GATE_LOG for w in writers if (w / GATE_LOG).is_file()}
    return {name: path.read_text("utf-8", "replace") for name, path in found.items()}
