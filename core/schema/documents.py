"""Top-level definitions: tests, interrupts and the project file nightplay.yaml."""

from __future__ import annotations

from typing import Annotated, ClassVar, Literal, Self

from pydantic import Field, JsonValue, model_validator

from core.i18n import Msg
from core.schema.fields import (
    CommandName,
    Count,
    Identifier,
    NonEmptyStr,
    Regex,
    Seconds,
    check_unique,
    definition_error,
)
from core.schema.godot import GodotSettings
from core.schema.steps import DefinitionModel, Expect, StateCondition, Step
from core.schema.unity import Engine, UnitySettings


class Source(DefinitionModel):
    """The checklist row a test came from."""

    sheet: NonEmptyStr
    item_id: NonEmptyStr


class FixtureCommand(DefinitionModel):
    """A debug command the game exposes, run before the steps (spec 5.2)."""

    command: CommandName
    args: dict[str, JsonValue] = Field(default_factory=dict)


class LogAssert(DefinitionModel):
    """At most ``max`` log entries at ``level`` or above, ignoring known noise (B6)."""

    level: Literal["error", "warning"] = "error"
    max: Count = 0
    ignore: list[Regex] = Field(default_factory=list)


class Assert(DefinitionModel):
    state: StateCondition | None = None
    log: LogAssert | None = None

    @model_validator(mode="after")
    def _check_exactly_one(self) -> Self:
        if (self.state is None) == (self.log is None):
            raise definition_error(Msg.ASSERT_EXACTLY_ONE)
        return self


class Timeouts(DefinitionModel):
    step_s: Seconds = 20.0
    total_s: Seconds = 300.0

    @model_validator(mode="after")
    def _check_step_fits_total(self) -> Self:
        if self.step_s > self.total_s:
            raise definition_error(
                Msg.TIMEOUT_STEP_EXCEEDS_TOTAL,
                step_s=f"{self.step_s:g}",
                total_s=f"{self.total_s:g}",
            )
        return self


def _check_unique_step_ids(steps: list[Step], field: str) -> None:
    check_unique([step.id for step in steps], Msg.STEP_DUPLICATE_ID, (field,), ("id",))


class TestDefinition(DefinitionModel):
    __test__: ClassVar[bool] = False  # keep pytest from collecting this class

    schema_ref: str = Field(alias="schema")
    id: Identifier
    title: NonEmptyStr
    source: Source | None = None
    tags: list[NonEmptyStr] = Field(default_factory=list)
    fixture: list[FixtureCommand] = Field(default_factory=list)
    steps: Annotated[list[Step], Field(min_length=1)]
    asserts: list[Assert] = Field(default_factory=list)
    interrupts: list[Identifier] = Field(default_factory=list)
    timeouts: Timeouts = Field(default_factory=Timeouts)

    @model_validator(mode="after")
    def _check_unique_names(self) -> Self:
        _check_unique_step_ids(self.steps, "steps")
        check_unique(self.interrupts, Msg.INTERRUPT_DUPLICATE, ("interrupts",))
        return self


class InterruptDefinition(DefinitionModel):
    """A screen that may appear at any time, and how to close it (B4)."""

    schema_ref: str = Field(alias="schema")
    id: Identifier
    title: NonEmptyStr | None = None
    detect: Expect
    dismiss: Annotated[list[Step], Field(min_length=1)]

    @model_validator(mode="after")
    def _check_unique_names(self) -> Self:
        _check_unique_step_ids(self.dismiss, "dismiss")
        return self


class InterruptSettings(DefinitionModel):
    always: list[Identifier] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check_unique_names(self) -> Self:
        check_unique(self.always, Msg.INTERRUPT_DUPLICATE, ("always",))
        return self


class LogSettings(DefinitionModel):
    ignore: list[Regex] = Field(default_factory=list)


class CheckSettings(DefinitionModel):
    """The page's check (ADR-0119): how many times a warning's runs run again to count it."""

    reruns: int = Field(default=2, ge=0, le=5)


class ProjectConfig(DefinitionModel):
    """nightplay.yaml: settings shared by every test in the project (ADR-0006)."""

    schema_ref: str = Field(alias="schema")
    interrupts: InterruptSettings = Field(default_factory=InterruptSettings)
    log: LogSettings = Field(default_factory=LogSettings)
    engine: Engine = "godot"  # ADR-0161: the game's engine; Godot unless it says unity
    godot: GodotSettings | None = None  # ADR-0015
    unity: UnitySettings | None = None  # ADR-0161
    check: CheckSettings = Field(default_factory=CheckSettings)  # ADR-0119
