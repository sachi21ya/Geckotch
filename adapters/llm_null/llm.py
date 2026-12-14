"""An LLM port that refuses every call, for runs without any LLM."""

from __future__ import annotations

from core.model import LLMRequest, LLMResponse
from core.ports import LLMUnavailableError


class NullLLM:
    def complete(self, request: LLMRequest) -> LLMResponse:
        raise LLMUnavailableError(f"no LLM is configured (purpose: {request.purpose})")
