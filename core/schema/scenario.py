"""nightplay/scenario@1: a path through a frame-stepped game (ADR-0015)."""

from __future__ import annotations

from typing import Annotated, Self

from pydantic import Field, model_validator

from core.i18n import Msg
from core.schema.documents import Assert, FixtureCommand, Timeouts
from core.schema.fields import Count, Identifier, NonEmptyStr, check_unique, definition_error
from core.schema.steps import DefinitionModel, StateCondition

Strength = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
FrameLimit = Annotated[int, Field(gt=0)]


class InputEvent(DefinitionModel):
    """Press or release an InputMap action before a frame of the step."""

    frame: Count  # counted from the start of the step
    action: Identifier
    pressed: bool = True
    strength: Strength = 1.0


class Until(DefinitionModel):
    """What ends a step; all given conditions must hold. There is no fixed wait.

    ``expr`` is a Godot expression the probe evaluates (ADR-0058); it holds when the
    value is truthy. One that cannot be evaluated yet (a node not there) does not hold.
    """

    screen: NonEmptyStr | None = None
    state: StateCondition | None = None
    expr: NonEmptyStr | None = None

    @model_validator(mode="after")
    def _check_not_empty(self) -> Self:
        if self.screen is None and self.state is None and self.expr is None:
            raise definition_error(Msg.UNTIL_EMPTY)
        return self


class ScenarioStep(DefinitionModel):
    id: Identifier
    intent: NonEmptyStr
    # Godot expressions run in order as the step starts (ADR-0058): a call of the game's
    # own functions, a scene change, a cheat (a position, a value set).
    do: list[NonEmptyStr] = Field(default_factory=list)
    inputs: list[InputEvent] = Field(default_factory=list)
    # Only a step that just does something may leave it out: it then runs no frame.
    until: Until | None = None
    max_frames: FrameLimit = 3600

    @model_validator(mode="after")
    def _check_until(self) -> Self:
        if self.until is None and (self.inputs or not self.do):
            raise definition_error(Msg.UNTIL_MISSING, at=("until",))
        return self

    @model_validator(mode="after")
    def _check_inputs_fit(self) -> Self:
        for index, event in enumerate(self.inputs):
            if event.frame >= self.max_frames:
                raise definition_error(
                    Msg.INPUT_BEYOND_LIMIT,
                    at=("inputs", index, "frame"),
                    frame=event.frame,
                    max_frames=self.max_frames,
                )
        return self


class ScenarioDefinition(DefinitionModel):
    schema_ref: str = Field(alias="schema")
    id: Identifier
    title: NonEmptyStr
    tags: list[NonEmptyStr] = Field(default_factory=list)
    fixture: list[FixtureCommand] = Field(default_factory=list)
    # Values to record all through the run: name -> a Godot expression (ADR-0058). The
    # probe reads them as the state "watch.<name>", so the twin observer writes them down
    # with every sample and an until can wait on them.
    watch: dict[Identifier, NonEmptyStr] = Field(default_factory=dict)
    steps: Annotated[list[ScenarioStep], Field(min_length=1)]
    asserts: list[Assert] = Field(default_factory=list)
    timeouts: Timeouts = Field(default_factory=Timeouts)

    @model_validator(mode="after")
    def _check_unique_step_ids(self) -> Self:
        check_unique([step.id for step in self.steps], Msg.STEP_DUPLICATE_ID, ("steps",), ("id",))
        return self
