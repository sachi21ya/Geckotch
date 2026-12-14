"""LLMPort for fully local operation: no call ever reaches an LLM (spec 3.4, 8)."""

from adapters.llm_null.llm import NullLLM

__all__ = ["NullLLM"]
