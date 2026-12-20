"""The gate of the make stage (ADR-0076): the parts the test writer's gate uses (ADR-0088).

Taken from loop-harness 614ef9e, as they were there: the deny paths a transcript must not name
(the developers' own, core/loop/deny_local.py), how the tools' inputs are read
from a stream-json transcript, and one check of a gate. The make stage's other checks (the
asserts diff, the agent's end, the judge args) are not part of the testers' release.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict

from core.loop import deny

# (a short name of the rule, the pattern on the lowered text with "/" for any slashes): the
# developers' own, from core/loop/deny_local.py (none in the testers' release)
DENY_RULES: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (rule, re.compile(pattern)) for rule, pattern in deny.GATE_RULES
)
_SLASHES = re.compile(r"\\+")


@dataclass(frozen=True)
class DenyHit:
    line: int  # 1-based, in the transcript
    rule: str


def deny_hits(lines: Iterable[str]) -> list[DenyHit]:
    """Every transcript line where the agent called a tool with a deny path in its input
    (a path it read or wrote, a command, a search), in any case and either slash style.

    Only the tools' inputs count (PM 11/26 08:5x): what a tool gave back and the agent's
    own words do not, since a repository file may name a deny path (an ADR quoting a
    hidden set) without the agent going there; ``--restricted`` keeps the file tools inside
    the worktree. A line that is not stream-json is searched whole.
    """
    hits: list[DenyHit] = []
    for number, line in enumerate(lines, start=1):
        for called in _tool_inputs(line):
            text = _SLASHES.sub("/", called.lower())
            hits.extend(
                DenyHit(number, rule) for rule, pattern in DENY_RULES if pattern.search(text)
            )
    return hits


def _tool_inputs(line: str) -> list[str]:
    """The inputs of the tool calls on a stream-json line, as text; the line itself when it
    is not stream-json."""
    try:
        event = json.loads(line)
    except ValueError:
        return [line]
    if not isinstance(event, dict) or event.get("type") != "assistant":
        return []
    message = event.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    if not isinstance(content, list):
        return []
    return [
        json.dumps(item.get("input"), ensure_ascii=False)
        for item in content
        if isinstance(item, dict) and item.get("type") == "tool_use"
    ]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class GateCheck(_Strict):
    name: str  # agent, transcript, asserts, args, pytest, ruff, mypy
    passed: bool
    detail: str = ""
    skipped: bool = False  # not run, since a check before it failed (not a failure of its own)
