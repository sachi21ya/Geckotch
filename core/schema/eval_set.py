"""The evaluation set file, eval/set.yaml (G7, ADR-0020).

Which branches of the game's repository hold a known bug, which branch they were cut
from, and how to bring each checked-out copy to the states explore starts from.
"""

from __future__ import annotations

from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from core.schema.fields import NonEmptyStr
from core.schema.steps import DefinitionModel

EVAL_SET_SCHEMA = "nightplay/eval-set@1"


class EvalCheckpoint(DefinitionModel):
    """A checkpoint that every checked-out copy makes again with its own code.

    The checkpoints folder is not in git, and a state saved by other code could hide
    or fake a bug, so each branch remakes it the way `nightplay checkpoint` would.
    """

    name: NonEmptyStr
    at: NonEmptyStr | None = None  # the game's own checkpoint id
    scenario: NonEmptyStr | None = None  # or a scenario (setups/ or scenarios/) ...
    step: NonEmptyStr | None = None  # ... up to the end of this step

    @model_validator(mode="after")
    def _one_source(self) -> Self:
        if (self.at is None) == (self.scenario is None):
            raise ValueError("give either at or scenario")
        if self.scenario is not None and self.step is None:
            raise ValueError("a scenario checkpoint needs step")
        return self


class EvalSet(DefinitionModel):
    schema_: Literal["nightplay/eval-set@1"] = Field(alias="schema")
    # The game's repository (any of its worktrees) and where the eval's own worktrees
    # go. Relative paths are relative to this file.
    repository: NonEmptyStr
    worktrees: NonEmptyStr
    base: NonEmptyStr  # the branch every bug branch was cut from ("main" in the tables)
    branches: Annotated[list[NonEmptyStr], Field(min_length=1)]
    runs: Annotated[int, Field(gt=0)] = 40  # explore runs per branch
    seed: int | None = None  # explore's plan; nightplay.yaml's seed when left out
    parallel: Annotated[int, Field(gt=0)] | None = None
    # Branches measured at the same time (R0, ADR-0021); the results do not depend on it.
    jobs: Annotated[int, Field(gt=0)] = 1
    # Shrink what a bug branch's explore found (the repro file). Whether it was found is
    # decided before shrinking, so turning it off changes only the time and the table's
    # repro column (R0, ADR-0021).
    shrink: bool = True
    checkpoints: list[EvalCheckpoint] = Field(default_factory=list)
    # A folder of scenarios written from the base alone (ADR-0058). The twin plays each in
    # every version, the same way, as the run "scenario/<id>". Relative to this file.
    scenarios: NonEmptyStr | None = None
