"""The repro file: how to fail the same way again (``nightplay replay``, ADR-0018).

A JSON file under nightplay/repro/: the game's commit, the start (seed, and a copy
of the checkpoint file when there is one), the shrunk moves, and the finding.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict, Field, JsonValue, ValidationError

from core.explore.model import Move, Start, Trial
from core.scenario.model import Watcher

FORMAT = "nightplay/repro@1"


class ReproError(Exception):
    pass


class _MoveModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    frame: int = Field(ge=0)
    action: str
    length: int = Field(gt=0)


class _CommandModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    command: str
    args: dict[str, JsonValue] = Field(default_factory=dict)


class _StartModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    name: str
    seed: int
    checkpoint_file: str | None = None  # next to the repro file
    at: str | None = None
    commands: list[_CommandModel] = Field(default_factory=list)


class _FindingModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    watcher: Watcher
    name: str
    scene: str | None
    frame: int | None
    message: str


class _ReproModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    format: str = Field(pattern=f"^{FORMAT}$")
    created_at: str
    game_commit: str | None
    master_seed: int
    trial_index: int
    original_moves: int
    start: _StartModel
    frames: int = Field(gt=0)
    moves: list[_MoveModel]
    finding: _FindingModel


@dataclass(frozen=True)
class FindingNote:
    watcher: Watcher
    name: str
    scene: str | None
    frame: int | None
    message: str


@dataclass(frozen=True)
class Repro:
    created_at: str
    game_commit: str | None
    master_seed: int
    trial_index: int
    original_moves: int
    start_name: str
    seed: int
    checkpoint_file: str | None
    at: str | None
    commands: tuple[tuple[str, dict[str, JsonValue]], ...]
    frames: int
    moves: tuple[Move, ...]
    finding: FindingNote

    def trial(self, checkpoint_path: str | None) -> Trial:
        start = Start(self.start_name, self.seed, checkpoint_path, self.at, self.commands)
        return Trial(self.trial_index, start, self.moves, self.frames)


def dump(repro: Repro) -> str:
    model = _ReproModel(
        format=FORMAT,
        created_at=repro.created_at,
        game_commit=repro.game_commit,
        master_seed=repro.master_seed,
        trial_index=repro.trial_index,
        original_moves=repro.original_moves,
        start=_StartModel(
            name=repro.start_name,
            seed=repro.seed,
            checkpoint_file=repro.checkpoint_file,
            at=repro.at,
            commands=[_CommandModel(command=c, args=a) for c, a in repro.commands],
        ),
        frames=repro.frames,
        moves=[_MoveModel(frame=m.frame, action=m.action, length=m.length) for m in repro.moves],
        finding=_FindingModel(**repro.finding.__dict__),
    )
    return json.dumps(model.model_dump(mode="json"), ensure_ascii=False, indent=2) + "\n"


def load(text: str) -> Repro:
    try:
        model = _ReproModel.model_validate_json(text)
    except ValidationError as error:
        raise ReproError(str(error)) from None
    return Repro(
        created_at=model.created_at,
        game_commit=model.game_commit,
        master_seed=model.master_seed,
        trial_index=model.trial_index,
        original_moves=model.original_moves,
        start_name=model.start.name,
        seed=model.start.seed,
        checkpoint_file=model.start.checkpoint_file,
        at=model.start.at,
        commands=tuple((c.command, dict(c.args)) for c in model.start.commands),
        frames=model.frames,
        moves=tuple(Move(m.frame, m.action, m.length) for m in model.moves),
        finding=FindingNote(**model.finding.model_dump()),
    )
