"""Unity's test runs that crashed natively before any test started (ADR-0161 addendum 17), read
from the lines the adapter leaves in each run's log (adapters/tests_ai/unity.py): how many were
run once more, and which crashed the second time too."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

from core.loop.codes import CRASHED, RETRIED
from core.unity.log import crashed

IMPORTS = ("import", "gate-import")  # a writer's imports of the version before (write.py, gate)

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


@dataclass(frozen=True)
class ImportTries:
    retries: int  # imports started again after a crash (addenda 13 and 29)
    fresh: int  # imports that went through only on the third try, on a Library made anew
    crashed: tuple[str, ...] = ()  # the logs of the tries that crashed, "writer/import.log"


def import_tries(writers: Iterable[Path]) -> ImportTries:
    """The writers' imports Unity crashed in, from the logs of their tries again
    (``import.second.log``, ``import.third.log``: adapters/tests_ai/unity.py)."""
    retries = fresh = 0
    logs: list[str] = []
    for writer in writers:
        for name in IMPORTS:
            second, third = writer / f"{name}.second.log", writer / f"{name}.third.log"
            retries += second.is_file() + third.is_file()
            fresh += third.is_file() and not crashed(third.read_text("utf-8", "replace"))
            # a try again is there only because the try before it crashed (adapter)
            logs += [f"{writer.name}/{name}.log"] * second.is_file()
            logs += [f"{writer.name}/{second.name}"] * third.is_file()
    return ImportTries(retries, fresh, tuple(logs))


def gate_logs(writers: Iterable[Path]) -> dict[str, str]:
    """The gate runs' logs of the writers that ran, by writer (the last is the gate that counts)."""
    found = {w.name: w / GATE_LOG for w in writers if (w / GATE_LOG).is_file()}
    return {name: path.read_text("utf-8", "replace") for name, path in found.items()}
