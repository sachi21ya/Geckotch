"""Values exchanged with a DevicePort."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

from core.model.geometry import Size


class AppState(StrEnum):
    RUNNING = "running"
    CRASHED = "crashed"
    NOT_RESPONDING = "not_responding"  # ANR on Android
    STOPPED = "stopped"


@dataclass(frozen=True)
class LaunchOptions:
    """How to start the app. ``parameters`` are adapter-specific (web: query string)."""

    parameters: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Screenshot:
    png: bytes
    size: Size


class LogLevel(StrEnum):
    DEBUG = "debug"
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"

    def at_least(self, other: LogLevel) -> bool:
        return _SEVERITY[self] >= _SEVERITY[other]


_SEVERITY = {LogLevel.DEBUG: 0, LogLevel.INFO: 1, LogLevel.WARNING: 2, LogLevel.ERROR: 3}


@dataclass(frozen=True)
class LogEntry:
    level: LogLevel
    message: str
    source: str  # where the device saw it, e.g. "console", "uncaught", "logcat"
    timestamp: datetime | None = None
