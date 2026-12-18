"""The gate of the make stage (ADR-0076): the parts the test writer's gate uses (ADR-0088).

Taken from loop-harness 614ef9e, as they were there: the deny paths a transcript must not name
(the hidden sets, the game, per-branch results, the miss studies), how the tools' inputs are read
from a stream-json transcript, and one check of a gate. The make stage's other checks (the
asserts diff, the agent's end, the judge args) are not part of the testers' release.

The deny paths are written so that this file does not itself trip the grep (a make
agent may read it): each pattern breaks its word with a one-letter class, and each rule
has a short name instead of its path.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict

# (a short name of the rule, the pattern on the lowered text with "/" for any slashes):
# the game's folder, every hidden set, the duel logs, the miss studies, per-branch results.
DENY_RULES: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (rule, re.compile(pattern))
    for rule, pattern in (
        ("game", r"(?:/dev|\.\.)/atob[a]rai(?![\w-])"),
        ("holdout", r"nightplay-h[o]ldout"),
        ("game-holdout", r"atob[a]rai-h[o]ldout"),
        # The sealed real fixes (v5 and on, PM 11/27): only the bench and the weekly check
        # read them; the hidden-set rule above already covers v5 and its weekly runs.
        ("realdev", r"nightplay-r[e]aldev"),
        ("duel", r"r6/d[u]el(?![\w-])"),
        ("why", r"w4-pm/wh[y]"),
        ("detail.tsv", r"runs/[^/\s\"']+/det[a]il\.tsv"),
        ("hits.tsv", r"runs/[^/\s\"']+/h[i]ts[^/\s\"']*\.tsv"),  # ADR-0075: book names
        # The measurer's copies of the hit verdicts, and the collection files that name them
        # (PM 11/26 00:4x): whole folders, so a new file name does not slip through.
        ("hits-folder", r"runs/h[i]ts(?![\w.-])"),
        ("collections", r"nightplay-notes/cycle/c[o]llections(?![\w.-])"),
        # A run's logs (the R bench, ADR-0083) and judgements name books in their paths.
        ("run-logs", r"runs/[^/\s\"']+/(?:l[o]gs|j[u]dged)(?![\w.-])"),
        ("champion-logs", r"cycle/rch[a]mpion(?![\w.-])"),  # kept champion logs (ADR-0083)
    )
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
