"""Values exchanged with a ProbePort (the SDK inside the game)."""

from __future__ import annotations

from dataclasses import dataclass

type JsonValue = dict[str, JsonValue] | list[JsonValue] | str | int | float | bool | None

# Reserved state path holding the name of the current screen (B2).
SCREEN_STATE_PATH = "app.screen"


@dataclass(frozen=True)
class ProbeInfo:
    protocol_version: int
    app_name: str
    app_version: str


@dataclass(frozen=True)
class CommandInfo:
    """A debug command registered by the game (spec 5.2)."""

    name: str
    description: str = ""
