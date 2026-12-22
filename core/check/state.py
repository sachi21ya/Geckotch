"""The state file of a check that runs in the background (ADR-0065).

A check (the two versions of the game played side by side) takes longer than an agent's
tool call may wait. So "start" writes this file and starts the run in a process of its
own; the run writes its end into the same file; "status" only reads it.
"""

from __future__ import annotations

from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

FORMAT = "geckotch/check@1"


class CheckStateError(ValueError):
    """The state file is not one this version can read."""


class Phase(Enum):
    NONE = "none"  # never started here
    RUNNING = "running"
    DONE = "done"  # the run wrote its end
    LOST = "lost"  # the process is gone without writing its end (stopped, crashed)


class CheckState(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    format: str = Field(default=FORMAT, pattern=f"^{FORMAT}$")
    # the twin run, the agent's AI tests (ADR-0066), v6's writer making them (ADR-0121), or
    # D's ``nightplay diff`` (ADR-0146)
    kind: Literal["twin", "observe", "make", "diff"] = "twin"
    project: str  # the folder with nightplay/nightplay.yaml (the quick twin's --project)
    base: str
    head: str
    started_at: str
    log: str
    pid: int | None = None  # None between writing the file and starting the process
    ended_at: str | None = None
    exit_code: int | None = None
    table: str | None = None  # the result table the run wrote, when it got that far
    replay: str | None = None  # the replay check's report after the twin (PM 11/27)
    triage: bool = False  # an observe check's find put to triage (ADR-0121)
    twice: bool = False  # a diff written twice (ADR-0147)
    # a diff's tests written again when the gate fails (ADR-0150); None: as the game's engine
    # says (ADR-0161 addendum 27)
    retry_gate: bool | None = None
    # Unity: code the players never get taken out when only it does not compile (ADR-0161
    # addendum 32)
    drop_editor: bool = True
    # Unity: the Test Framework added to the copies when the project does not list it
    # (ADR-0161 addendum 33)
    add_test_framework: bool = True

    def to_text(self) -> str:
        return self.model_dump_json(indent=1) + "\n"

    def finished(
        self, *, exit_code: int, ended_at: str, table: str | None, replay: str | None = None
    ) -> CheckState:
        return self.model_copy(
            update={"exit_code": exit_code, "ended_at": ended_at, "table": table, "replay": replay}
        )


def read_state(text: str) -> CheckState:
    try:
        return CheckState.model_validate_json(text)
    except ValidationError as error:
        raise CheckStateError(str(error)) from error


def phase(state: CheckState | None, *, alive: bool) -> Phase:
    if state is None:
        return Phase.NONE
    if state.exit_code is not None:
        return Phase.DONE
    if state.pid is None or alive:
        return Phase.RUNNING
    return Phase.LOST


def tail(text: str, count: int) -> list[str]:
    lines = [line for line in text.splitlines() if line.strip()]
    return lines[-count:] if count > 0 else []
