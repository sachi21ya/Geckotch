"""The deny lists the gate and the writer use (ADR-0069, 2026-12-21): the developers' own, from
core/loop/deny_local.py; empty in the testers' release, which leaves that module out."""

from __future__ import annotations

try:
    from core.loop.deny_local import GATE_RULES, NOTES_FOLDER, WRITER_RULES
except ImportError:  # the testers' release
    GATE_RULES, WRITER_RULES, NOTES_FOLDER = (), (), ""

__all__ = ["GATE_RULES", "NOTES_FOLDER", "WRITER_RULES"]
