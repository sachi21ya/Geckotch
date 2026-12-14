"""The optional godot section of nightplay.yaml (ADR-0015)."""

from __future__ import annotations

from typing import Annotated, Literal, Self

from pydantic import Field, JsonValue, model_validator

from core.i18n import Msg
from core.schema.fields import CommandName, Identifier, NonEmptyStr, Seconds, definition_error
from core.schema.steps import DefinitionModel

Ratio = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
PositiveInt = Annotated[int, Field(gt=0)]


class ScreenThresholds(DefinitionModel):
    """Luminance limits of the screen watcher, from 0 (black) to 1 (white)."""

    dark_below: Ratio = 0.04
    flat_below: Ratio = 0.015


class ExploreCommand(DefinitionModel):
    """A game command run after the start of every explore run (like a fixture)."""

    command: CommandName
    args: dict[str, JsonValue] = Field(default_factory=dict)


class ExploreStart(DefinitionModel):
    """Where explore runs begin: a saved checkpoint, or the game's own checkpoint id."""

    name: Identifier
    checkpoint: Identifier | None = None  # nightplay/checkpoints/<checkpoint>.cfg
    at: NonEmptyStr | None = None  # the game's checkpoint id, through checkpoint.jump
    vary_seed: bool = False  # with at: a new game seed for every run

    @model_validator(mode="after")
    def _check_one_source(self) -> Self:
        if (self.checkpoint is None) == (self.at is None):
            raise definition_error(Msg.EXPLORE_START_SOURCE)
        if self.vary_seed and self.at is None:
            raise definition_error(Msg.EXPLORE_VARY_SEED_NEEDS_AT, at=("vary_seed",))
        return self


class ExploreSettings(DefinitionModel):
    """What explore may press, how long, and from where (ADR-0018).

    Left out, the actions are every action in project.godot's [input] section and the
    start is the game as it boots into its main scene (ADR-0023): a game NightPlay has
    never seen can be explored with no glue at all.
    """

    actions: list[Identifier] = Field(default_factory=list)
    starts: list[ExploreStart] = Field(default_factory=list)
    commands: list[ExploreCommand] = Field(default_factory=list)  # after the start
    moves: PositiveInt = 30
    frames: PositiveInt = 1800
    min_move_frames: PositiveInt = 6
    max_move_frames: PositiveInt = 90
    parallel: PositiveInt = 4
    clicks: bool = False  # G5b: also click buttons and the game's targets (ui.targets)
    look_pixels: Annotated[int, Field(ge=0)] = 0  # G5b: also move the mouse up to this far

    @model_validator(mode="after")
    def _check_lengths(self) -> Self:
        if self.min_move_frames > self.max_move_frames:
            raise definition_error(Msg.EXPLORE_MOVE_FRAMES, at=("min_move_frames",))
        return self


class ClassifySettings(DefinitionModel):
    """What classify reads as the game's spec, and which model it asks (G6, ADR-0019)."""

    model: NonEmptyStr = "claude-opus-5-5"
    # Paths relative to nightplay.yaml. Later ones override earlier ones; the answers
    # people gave (decisions.md next to nightplay.yaml) are always read last.
    sources: Annotated[list[NonEmptyStr], Field(min_length=1)]


class GodotSettings(DefinitionModel):
    """How to launch a Godot game and how strictly to watch it."""

    executable: NonEmptyStr | None = None  # NIGHTPLAY_GODOT overrides it
    project: NonEmptyStr  # the folder of project.godot, relative to nightplay.yaml
    seed: int = 42
    fixed_fps: PositiveInt = 60
    chunk_frames: PositiveInt = 15
    response_timeout_s: Seconds = 15.0
    # A game command (a fixture's checkpoint.jump, for example) can do seconds of work
    # in one call, such as playing the earlier nights; it gets its own, longer limit so
    # that response_timeout_s can stay short for frame steps, where a hang shows (G7).
    command_timeout_s: Seconds = 60.0
    stall_s: Seconds = 30.0
    screen: ScreenThresholds = Field(default_factory=ScreenThresholds)
    explore: ExploreSettings = Field(default_factory=ExploreSettings)
    # Godot mixes sound against the wall clock, so when a sound ends depends on how fast
    # the machine ran the frames. "stopped" holds the audio driver while NightPlay runs
    # the game: sounds start and never end, the same way every run. "live" lets them
    # play, for a game that waits for a sound to end (ADR-0023).
    audio: Literal["stopped", "live"] = "stopped"
    classify: ClassifySettings | None = None
    # The AI tests sped up (--fixed-fps 60 --disable-vsync), only for a game whose values
    # stayed the same sped up in ``nightplay fast-check`` (ADR-0134). Off by default.
    fast: bool = False
