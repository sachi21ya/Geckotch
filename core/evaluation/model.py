"""What one evaluation run measured, per branch (G7, ADR-0020).

Saved as JSON next to the Markdown table, so the next run can compare with it.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

RESULT_FORMAT = "nightplay/eval-result@1"


class Method(StrEnum):
    VERIFY = "verify"
    EXPLORE = "explore"
    SETUP = "setup"  # making an explore checkpoint failed on the branch, twice alike


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Detection(_Model):
    """One way NightPlay noticed the bug of a branch."""

    method: Method
    watcher: str  # a Watcher value, or a scenario failure kind such as expect_not_met
    name: str
    scene: str | None = None
    scenario: str | None = None  # verify: the scenario; setup: the checkpoint
    trial: int | None = None  # explore: the run that found it, counted from 1
    runs: int | None = None  # explore: runs made until it stopped
    moves_before: int | None = None  # explore: moves of that run ...
    moves_after: int | None = None  # ... and after shrinking
    repro: str | None = None  # explore: the repro file
    on_main: int = 0  # explore: runs on main that saw the same thing (any run)


class BranchResult(_Model):
    branch: str
    commit: str
    duration_s: float
    detections: list[Detection] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)  # for people, in Japanese

    @property
    def found(self) -> bool:
        return bool(self.detections)

    def methods(self) -> set[Method]:
        return {detection.method for detection in self.detections}


class Alarm(_Model):
    """Something the base branch showed. The base has no planted bug, so these are
    false alarms, or real bugs and open questions that are already known."""

    method: Method
    watcher: str
    name: str
    scene: str | None = None
    scenario: str | None = None  # verify
    trials: list[int] = Field(default_factory=list)  # explore: run indexes, from 0

    def key(self) -> tuple[str, str, str, str | None, str | None]:
        return (self.method.value, self.watcher, self.name, self.scene, self.scenario)


class BaseResult(_Model):
    branch: str
    commit: str
    duration_s: float
    alarms: list[Alarm] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class EvalResult(_Model):
    format: Literal["nightplay/eval-result@1"] = "nightplay/eval-result@1"
    stamp: str  # also the file name
    created_at: str
    nightplay_commit: str | None
    runs: int
    seed: int
    base: BaseResult
    branches: list[BranchResult]
    # The import logs set aside before an import was run again, one per retry (ADR-0041).
    retried_imports: list[str] = Field(default_factory=list)
