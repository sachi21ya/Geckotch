"""Ports of ``nightplay setup`` (ADR-0091): where Godot may be, and one question to the person."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Protocol


class GodotPlacesPort(Protocol):
    def candidates(self, environ: Mapping[str, str]) -> list[str]:
        """Every Godot executable found in the usual places, the PATH's first, each once."""
        ...


AskPort = Callable[[str], str]  # one question to the person; "" when they answer nothing
