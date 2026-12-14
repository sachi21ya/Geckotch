"""One check as the page and the feedback read it: the twin's result
(``<results>/<stamp>.json``) with the replay check's report beside it when there is one
(``<results>/replay/<stamp>.json``, PM 11/27)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from core.replay.check import ReplayReadError, parse_report
from core.ui.checks import Check, CheckReadError, parse_check
from core.ui.replay import with_replay

REPLAY = "replay"  # as apps/cli/replay_check.py writes it
FAILED = "failed"  # a check that stopped before its table (PM 11/27)
FAILED_SCHEMA = "nightplay/check-failed@1"


@dataclass(frozen=True)
class Failed:
    stamp: str
    at: str
    base: str
    head: str
    code: int
    reason: str  # the last line the check said
    log: str


def stamp_of(started_at: str) -> str:
    """A check's stamp from its start (2026-11-27T01:30:05 -> 20261127-013005)."""
    try:
        return f"{datetime.fromisoformat(started_at):%Y%m%d-%H%M%S}"
    except ValueError:
        return "".join(c for c in started_at if c.isdigit())[:14]


def failed_file(results: Path, stamp: str) -> Path:
    return results / FAILED / f"{stamp}.json"


def write_failed(results: Path, failed: Failed) -> Path:
    file = failed_file(results, failed.stamp)
    file.parent.mkdir(parents=True, exist_ok=True)
    data = {"schema": FAILED_SCHEMA, **failed.__dict__}
    file.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return file


def read_failed(file: Path) -> Failed | None:
    try:
        data = json.loads(file.read_text(encoding="utf-8"))
        if data.pop("schema", None) != FAILED_SCHEMA:
            return None
        return Failed(**data)
    except (OSError, ValueError, TypeError):
        return None


def failed_checks(results: Path) -> list[Failed]:
    found = (read_failed(f) for f in sorted((results / FAILED).glob("*.json")))
    return [one for one in found if one is not None]


def load_check(file: Path) -> Check:
    """Raises OSError or CheckReadError for the twin's result; a replay report that cannot be
    read is left out (the twin's check still shows)."""
    check = parse_check(file.read_text(encoding="utf-8"))
    report = file.parent / REPLAY / file.name
    try:
        return with_replay(check, parse_report(report.read_text(encoding="utf-8")))
    except (OSError, ReplayReadError):
        return check


__all__ = [
    "CheckReadError",
    "Failed",
    "failed_checks",
    "failed_file",
    "load_check",
    "read_failed",
    "stamp_of",
    "write_failed",
]
