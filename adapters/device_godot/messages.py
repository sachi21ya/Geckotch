"""Results of the methods the Godot addon adds to probe protocol v1 (ADR-0014)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, JsonValue


class _Message(BaseModel):
    model_config = ConfigDict(strict=True, extra="ignore", frozen=True)


class SceneResult(_Message):
    scene: str


class UiTarget(_Message):
    """A button the probe can press now (ui.targets): its path, words and place."""

    name: str
    x: float | int
    y: float | int
    text: str = ""


class TargetsResult(_Message):
    targets: list[UiTarget]


class WireEvent(_Message):
    kind: str
    frame: int
    scene: str
    data: dict[str, JsonValue] = Field(default_factory=dict)


class SavedResult(_Message):
    scene: str
    frame: int


class LoadedResult(_Message):
    scene: str


class PathsResult(_Message):
    paths: list[str]


class AdvanceResult(_Message):
    frame: int
    scene: str
    events: list[WireEvent] = Field(default_factory=list)
