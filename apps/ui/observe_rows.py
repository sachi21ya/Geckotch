"""The checks made with the tests (observe, ADR-0121) as the page lists and opens them, beside the
twin's: ``<stamp>.json`` (observe-judge's result, with the commits and the verdict in words) and
``<stamp>.md`` (its report) in the game's observe results folder (apps/cli/observe_quick.py)."""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

PREFIX = "observe-"  # a row's stamp: never one of the twin's
STAMP = re.compile(r"\d{8}-\d{6}")


def observe_rows(folder: Path | None) -> tuple[list[dict[str, object]], int]:
    """The rows, and how many results could not be read."""
    rows: list[dict[str, object]] = []
    unreadable = 0
    if folder is None:
        return rows, unreadable
    for file in sorted(folder.glob("*.json")):
        said = _read(file)
        if said is None:
            unreadable += 1
            continue
        found = bool(said.get("found"))
        rows.append({"stamp": PREFIX + file.stem, "kind": "observe", "at": _at(file.stem),
                     "base": str(said.get("base", "")), "head": str(said.get("head", "")),
                     "branches": 0, "changed": int(found), "failed": False,
                     "changed_text": str(said.get("verdict", "")), "replay_text": "",
                     "replay_diverged": 0})  # fmt: skip
    return rows, unreadable


def observe_one(folder: Path | None, stamp: str) -> dict[str, object] | None:
    """One check as the page opens it: its report, or None when there is none."""
    name = stamp.removeprefix(PREFIX)
    if folder is None or not STAMP.fullmatch(name):
        return None
    said = _read(folder / f"{name}.json")
    if said is None:
        return None
    try:
        report = (folder / f"{name}.md").read_text(encoding="utf-8")
    except OSError:
        report = ""
    return {"kind": "observe", "stamp": stamp, "at": _at(name), "base": str(said.get("base", "")),
            "head": str(said.get("head", "")), "found_text": str(said.get("verdict", "")),
            "report": report}  # fmt: skip


def sort_key(row: dict[str, object]) -> str:
    """Newest first across both kinds: by the time in the stamp."""
    return str(row["stamp"]).removeprefix(PREFIX)


def _read(file: Path) -> dict[str, object] | None:
    try:
        said = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return said if isinstance(said, dict) and "found" in said else None


def _at(stamp: str) -> str:
    try:
        return datetime.strptime(stamp, "%Y%m%d-%H%M%S").strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return stamp
