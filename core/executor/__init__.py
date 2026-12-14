"""Deterministic test execution: condition waits, locator fallback, interrupts (T0-6)."""

from core.executor.executor import PROTOCOL_VERSION, Executor
from core.executor.locate import match_text, match_ui_path, ui_path_of
from core.executor.observer import ExecutionObserver, NullObserver
from core.executor.settings import ExecutorSettings
from core.executor.waiting import wait_until

__all__ = [
    "PROTOCOL_VERSION",
    "ExecutionObserver",
    "Executor",
    "ExecutorSettings",
    "NullObserver",
    "match_text",
    "match_ui_path",
    "ui_path_of",
    "wait_until",
]
