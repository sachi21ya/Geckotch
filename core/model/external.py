"""Values exchanged with the LLM, tracker and store ports.

The LLM and tracker shapes are provisional; T2-1 and T3-3 will revise them.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from core.model.probe import JsonValue


@dataclass(frozen=True)
class LLMMessage:
    role: Literal["user", "assistant"]
    text: str
    images: tuple[bytes, ...] = ()  # PNG


@dataclass(frozen=True)
class LLMRequest:
    purpose: str  # e.g. "judge", "author"; recorded with every call (spec 5.3 LlmCall)
    model: str
    prompt_version: str
    system: str
    messages: tuple[LLMMessage, ...]
    max_output_tokens: int
    # A JSON Schema the answer must follow (structured outputs). The caller still
    # validates the answer with pydantic before using it (CLAUDE.md).
    json_schema: Mapping[str, JsonValue] | None = None
    cache_system: bool = False  # the system prompt is long and reused: cache it


@dataclass(frozen=True)
class LLMResponse:
    text: str
    input_tokens: int
    output_tokens: int


@dataclass(frozen=True)
class TextFile:
    name: str  # path relative to the project root, shown in messages
    text: str


@dataclass(frozen=True)
class ArtifactRef:
    key: str  # relative path such as "run-1/shop-buy-potion/s1-after.png"
    media_type: str


@dataclass(frozen=True)
class TicketDraft:
    title: str
    body_markdown: str
    labels: tuple[str, ...] = ()
    attachments: tuple[ArtifactRef, ...] = ()


@dataclass(frozen=True)
class TicketRef:
    key: str
    url: str


@dataclass(frozen=True)
class Workspace:
    """A checked-out copy of a repository at one commit (G7, ADR-0020)."""

    path: Path
    commit: str  # the full commit id that is checked out


@dataclass(frozen=True)
class FileChange:
    """One file that differs between two versions of a repository (ADR-0025).

    ``old``/``new`` are None when the file is not there on that side or is not text.
    """

    path: str
    old: str | None
    new: str | None
    binary: bool = False
