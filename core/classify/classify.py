"""Sort what NightPlay saw into bug / spec gap / intended, with quoted evidence (G6).

The LLM answers in a fixed JSON shape (structured outputs), and the answer is checked
here before use: pydantic validates the shape, and every quote must appear verbatim
in the document it names. Anything that fails becomes NEEDS_REVIEW. A spec gap is never
settled by the model: it comes back as a question for a person (ADR-0019).
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, ValidationError, model_validator

from core.model import JsonValue, LLMMessage, LLMRequest
from core.ports import LLMPort, LLMUnavailableError

PROMPT_VERSION = "classify@1"
MAX_OUTPUT_TOKENS = 4000

INSTRUCTIONS = """You sort one thing that NightPlay, an automated game tester, observed in a game.

Answer with exactly one label:
- "bug": the game's documents say this must not happen, or it is a crash, a script
  error, a hang, or a missing node or resource. Errors and crashes are bugs even
  when no document mentions them.
- "intended": the game's documents say it is meant to be this way.
- "spec_gap": no document decides it. Do not guess what the designer wanted; write
  the one question a person must answer to decide it.

Evidence: for "bug" and "intended", quote the sentences that decide it, copied
character for character from the documents below, each with the document's name.
For an error or crash with no document about it, quote the error message itself with
the source "observation". For "spec_gap", quote what comes closest, or give no quotes.

Write "reason" and "question" in Japanese. Leave "question" empty unless the label
is "spec_gap".

The game's documents follow. Later documents in the list override earlier ones where
they disagree."""

ANSWER_SCHEMA: dict[str, JsonValue] = {
    "type": "object",
    "properties": {
        "label": {"type": "string", "enum": ["bug", "spec_gap", "intended"]},
        "reason": {"type": "string"},
        "quotes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"source": {"type": "string"}, "text": {"type": "string"}},
                "required": ["source", "text"],
                "additionalProperties": False,
            },
        },
        "question": {"type": "string"},
    },
    "required": ["label", "reason", "quotes", "question"],
    "additionalProperties": False,
}
OBSERVATION_SOURCE = "observation"


class Label(StrEnum):
    BUG = "bug"
    SPEC_GAP = "spec_gap"
    INTENDED = "intended"
    NEEDS_REVIEW = "needs_review"  # the answer could not be trusted; a person decides


@dataclass(frozen=True)
class SpecSource:
    name: str
    text: str


@dataclass(frozen=True)
class Quote:
    source: str
    text: str


@dataclass(frozen=True)
class Classification:
    label: Label
    reason: str
    quotes: tuple[Quote, ...] = ()
    question: str = ""
    problems: tuple[str, ...] = ()  # why it needs review, in English
    input_tokens: int = 0
    output_tokens: int = 0


class _Quote(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    source: str
    text: str


class _Answer(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    label: Literal["bug", "spec_gap", "intended"]
    reason: str
    quotes: list[_Quote]
    question: str

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.label == "spec_gap" and not self.question.strip():
            raise ValueError("a spec gap needs a question for a person")
        if self.label != "spec_gap" and not self.quotes:
            raise ValueError(f"{self.label} needs at least one quote")
        return self


def classify(
    observation: str, sources: Sequence[SpecSource], llm: LLMPort, model: str
) -> Classification:
    request = LLMRequest(
        purpose="classify",
        model=model,
        prompt_version=PROMPT_VERSION,
        system=_system(sources),
        messages=(LLMMessage("user", observation),),
        max_output_tokens=MAX_OUTPUT_TOKENS,
        json_schema=ANSWER_SCHEMA,
        cache_system=True,
    )
    try:
        response = llm.complete(request)
    except LLMUnavailableError as error:
        return Classification(Label.NEEDS_REVIEW, "", problems=(str(error),))
    used = (response.input_tokens, response.output_tokens)
    try:
        answer = _Answer.model_validate(json.loads(response.text))
    except (ValueError, ValidationError) as error:
        return Classification(
            Label.NEEDS_REVIEW,
            "",
            problems=(f"malformed answer: {error}",),
            input_tokens=used[0],
            output_tokens=used[1],
        )
    quotes = tuple(Quote(q.source, q.text) for q in answer.quotes)
    texts = {source.name: _flat(source.text) for source in sources}
    texts[OBSERVATION_SOURCE] = _flat(observation)
    missing = [q for q in quotes if _flat(q.text) not in texts.get(q.source, "")]
    if missing:
        names = ", ".join(f"{q.source}: {q.text[:40]}" for q in missing)
        return Classification(
            Label.NEEDS_REVIEW,
            answer.reason,
            quotes,
            answer.question,
            (f"quotes not found in their documents: {names}",),
            input_tokens=used[0],
            output_tokens=used[1],
        )
    return Classification(
        Label(answer.label),
        answer.reason,
        quotes,
        answer.question,
        (),
        input_tokens=used[0],
        output_tokens=used[1],
    )


def _system(sources: Sequence[SpecSource]) -> str:
    parts = [INSTRUCTIONS]
    for source in sources:
        parts.append(f'<document name="{source.name}">\n{source.text}\n</document>')
    return "\n\n".join(parts)


def _flat(text: str) -> str:
    """Whitespace and Markdown table bars do not count when matching a quote."""
    return re.sub(r"[\s|]+", "", text)
