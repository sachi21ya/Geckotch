"""geckotch.yaml, next to nightplay.yaml in the game's NightPlay folder (ADR-0064).

schema: geckotch/project@1
every: 30                 # a print every this many frames
states: [player.pos, ...] # state paths of the glue that a print holds
watch: {name: expr}       # Godot expressions a print holds too (read as watch.<name>)
settings: {name: expr}    # what the game's settings are; a replay must find the same
starts: {A: night3_start} # the places a play may start (checkpoints of the game)
bot: {moves: 30}          # the bot's play: this many random moves
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from io import StringIO
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError

from core.i18n import Msg, t
from core.schema.pydantic_errors import placement

SCHEMA = "geckotch/project@1"
SETTINGS_PREFIX = "settings_"
_NAME = re.compile(r"[A-Za-z0-9_]{1,64}")


class TapeConfigError(Exception):
    """geckotch.yaml cannot be read; the message names the file."""


class _Bot(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    moves: int = Field(default=30, gt=0)


class _Config(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    schema_: Literal["geckotch/project@1"] = Field(alias="schema")
    every: int = Field(default=30, gt=0)
    states: list[str] = Field(default_factory=list)
    watch: dict[str, str] = Field(default_factory=dict)
    settings: dict[str, str] = Field(default_factory=dict)
    starts: dict[str, str] = Field(min_length=1)
    bot: _Bot = Field(default_factory=_Bot)

    @field_validator("watch", "settings")
    @classmethod
    def _names(cls, value: dict[str, str]) -> dict[str, str]:
        for name in value:
            if not _NAME.fullmatch(name):
                raise ValueError(f"a name may hold letters, digits and _ only: {name!r}")
        return value


@dataclass(frozen=True)
class TapeConfig:
    every: int
    states: tuple[str, ...]
    watches: tuple[tuple[str, str], ...]
    settings: tuple[tuple[str, str], ...]
    starts: Mapping[str, str]
    bot_moves: int

    @property
    def print_paths(self) -> tuple[str, ...]:
        return (*self.states, *(f"watch.{name}" for name, _ in self.watches))

    @property
    def settings_paths(self) -> tuple[str, ...]:
        return tuple(f"watch.{SETTINGS_PREFIX}{name}" for name, _ in self.settings)

    @property
    def all_watches(self) -> tuple[tuple[str, str], ...]:
        """Every expression to register with np.watch before a play starts."""
        return (*self.watches, *((SETTINGS_PREFIX + n, e) for n, e in self.settings))


def _said(error: ValidationError) -> str:
    """A key in the wrong place or unknown, in one Japanese line each (rc13); anything else as
    pydantic says it."""
    lines = []
    for detail in error.errors(include_url=False):
        if detail["type"] == "extra_forbidden" and detail["loc"]:
            name = str(detail["loc"][-1])
            lines.append(placement(_Config, name) or t(Msg.FIELD_UNKNOWN, field=name))
    return " ".join(lines) if len(lines) == error.error_count() else str(error)


def load_tape_config(text: str, source: str) -> TapeConfig:
    try:
        data = YAML(typ="safe").load(StringIO(text))
    except YAMLError as error:
        raise TapeConfigError(f"{source}: {error}") from None
    try:
        model = _Config.model_validate(data)
    except ValidationError as error:
        raise TapeConfigError(f"{source}: {_said(error)}") from None
    return TapeConfig(
        every=model.every,
        states=tuple(model.states),
        watches=tuple(model.watch.items()),
        settings=tuple(model.settings.items()),
        starts=dict(model.starts),
        bot_moves=model.bot.moves,
    )
