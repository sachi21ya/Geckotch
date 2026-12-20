"""The paths no agent may read (ADR-0069, 2026-12-21): the developers' own, from
adapters/llm_claude_cli/deny_local.py, with "~" in their words; empty in the testers' release,
which leaves that module out."""

from __future__ import annotations

try:
    from adapters.llm_claude_cli.deny_local import AGENT_PATHS, WRITER_PATHS
except ImportError:  # the testers' release
    AGENT_PATHS, WRITER_PATHS = (), ()

__all__ = ["AGENT_PATHS", "WRITER_PATHS"]
