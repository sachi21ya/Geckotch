"""LLMPort on the Claude API through the official Anthropic SDK (G6).

Credentials come from the environment (ANTHROPIC_API_KEY, or an `ant auth login`
profile); nothing is written in code or YAML. Server-side fallbacks are on: if a
safety classifier declines, the API re-runs the request on another model in the same
call instead of failing.
"""

from __future__ import annotations

from typing import Any

import anthropic

from core.model import LLMRequest, LLMResponse
from core.ports import LLMUnavailableError

FALLBACK_BETA = "server-side-fallback-2026-07-01"
DEFAULT_EFFORT = "medium"  # classification: Opus 5.5's own default, set explicitly


class AnthropicLLM:
    def __init__(self, client: Any | None = None, *, effort: str = DEFAULT_EFFORT) -> None:
        self._client: Any = client if client is not None else anthropic.Anthropic()
        self._effort = effort

    def complete(self, request: LLMRequest) -> LLMResponse:
        output_config: dict[str, Any] = {"effort": self._effort}
        if request.json_schema is not None:
            output_config["format"] = {"type": "json_schema", "schema": dict(request.json_schema)}
        system: list[dict[str, Any]] = [{"type": "text", "text": request.system}]
        if request.cache_system:
            system[0]["cache_control"] = {"type": "ephemeral"}
        messages = [{"role": m.role, "content": m.text} for m in request.messages]
        try:
            response = self._client.beta.messages.create(
                model=request.model,
                max_tokens=request.max_output_tokens,
                system=system,
                messages=messages,
                output_config=output_config,
                betas=[FALLBACK_BETA],
                fallbacks="default",
            )
        except (anthropic.APIStatusError, anthropic.APIConnectionError) as error:
            raise LLMUnavailableError(f"{request.purpose}: {error}") from error
        if response.stop_reason == "refusal":
            raise LLMUnavailableError(f"{request.purpose}: the model declined (refusal)")
        if response.stop_reason == "max_tokens":
            raise LLMUnavailableError(f"{request.purpose}: the answer was cut at max_tokens")
        text = "".join(block.text for block in response.content if block.type == "text")
        usage = response.usage
        return LLMResponse(text, int(usage.input_tokens), int(usage.output_tokens))
