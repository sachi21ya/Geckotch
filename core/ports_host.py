"""Ports for the processes on the person's own PC: what they see on their desktop (ADR-0087),
and the Godot processes a test writer left (ADR-0088)."""

from __future__ import annotations

from typing import Protocol


class ProcessSweepPort(Protocol):
    def kill_matching(self, text: str) -> int:
        """Stop every process whose command line holds ``text`` (a folder of a writer's own,
        so nothing else matches): how many were stopped (ADR-0088)."""
        ...


class ScreenWatchPort(Protocol):
    def front(self) -> str:
        """The file name of the program whose window is in front ("" when none)."""
        ...

    def cursor(self) -> tuple[int, int]:
        """Where the person's cursor is, in screen pixels."""
        ...
