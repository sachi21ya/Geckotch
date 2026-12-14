"""One question to a fresh model (the triage of a find, ADR-0061; v6's form, ADR-0121)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable


class AskError(Exception):
    """The model could not be asked (not installed, not signed in, out of time)."""


class TransientAskError(AskError):
    """The model cannot be asked for a while: rate limit, login expired, network (ADR-0078)."""


class AskPort(Protocol):
    """One question to a fresh model; its whole answer as text."""

    def ask(self, request: str) -> str:
        """Raises AskError (TransientAskError when it is worth asking again later)."""
        ...


@dataclass(frozen=True)
class Answered:
    text: str
    cost_usd: float | None  # what the ask cost, as the model's CLI said; None when it did not


@runtime_checkable
class CostedAskPort(AskPort, Protocol):
    """An ask that also says what it cost (PM np-pm-3 12/03, line 2876; ADR-0133)."""

    def ask_costed(self, request: str) -> Answered:
        """As ``ask``, with the cost. Raises AskError (TransientAskError as ``ask``)."""
        ...
