"""Turn engine logs and addon events into watcher findings (ADR-0016)."""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence

from core.model import GameEvent, GameEventKind, LogEntry, LogLevel
from core.scenario.model import Finding, Watcher
from core.verifier.asserts import ignored

# Engine lines that mean something the game asked for is not there (the missing watcher).
MISSING_PATTERNS: tuple[str, ...] = (
    r"Node not found",
    r"Failed loading resource",
    r"Cannot open file",
    r"File not found",
    r"Attempt to open script .* resulted in error",
    r"non-existent resource",
    r"Can't load from path",
    r"Unable to find (?:the )?(?:node|resource|file)",
)
# Printed by the engine on every exit. A normal quit hides them behind the addon's quit
# marker; after a crash they would only repeat that the game ended.
EXIT_NOISE: tuple[str, ...] = (r"still in use at exit", r"instances were leaked at exit")
_NUMBERS = re.compile(r"(?<![A-Za-z])[-#]?\d+(?:\.\d+)?")
_NAME_LIMIT = 120

_EVENT_WATCHERS = {
    GameEventKind.VIOLATION: Watcher.INVARIANT,
    GameEventKind.STALL: Watcher.STALL,
    GameEventKind.SCREEN: Watcher.SCREEN,
}


def findings_from_logs(
    entries: Iterable[LogEntry],
    ignore: Sequence[str],
    *,
    frame: int | None,
    scene: str | None,
    step_id: str | None,
) -> list[Finding]:
    """Errors become findings: missing ones for the missing watcher, the rest for error."""
    found = []
    for entry in entries:
        if not entry.level.at_least(LogLevel.ERROR) or ignored(entry.message, ignore):
            continue
        if ignored(entry.message, EXIT_NOISE):
            continue
        missing = any(re.search(pattern, entry.message) for pattern in MISSING_PATTERNS)
        found.append(
            Finding(
                watcher=Watcher.MISSING if missing else Watcher.ERROR,
                name=log_name(entry.message),
                message=entry.message,
                frame=frame,
                scene=scene,
                step_id=step_id,
            )
        )
    return found


def findings_from_events(events: Iterable[GameEvent], step_id: str | None) -> list[Finding]:
    found = []
    for event in events:
        watcher = _EVENT_WATCHERS.get(event.kind)
        if watcher is None:
            continue
        name = event.data.get("name")
        message = event.data.get("message")
        found.append(
            Finding(
                watcher=watcher,
                name=str(name) if name is not None else event.kind.value,
                message=str(message) if message is not None else "",
                frame=event.frame,
                scene=event.scene,
                step_id=step_id,
                data=dict(event.data),
            )
        )
    return found


def log_name(message: str) -> str:
    """The first line with numbers and object ids blanked, so repeats compare equal."""
    first = message.splitlines()[0] if message else ""
    return _NUMBERS.sub("#", first).strip()[:_NAME_LIMIT]
