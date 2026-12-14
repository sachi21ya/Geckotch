"""Checkpoints: what was saved next to the game's own file, and how to compare (ADR-0017).

The game writes <name>.cfg itself (Godot text, through the addon). NightPlay writes
<name>.json beside it: where it came from, the game's commit, and every state value
read when it was saved, so a jump can prove it arrived in the same state.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from dataclasses import dataclass, field

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from core.model import JsonValue

STATE_SUFFIX = ".cfg"
META_SUFFIX = ".json"
META_FORMAT = "nightplay/checkpoint-meta@1"
_TOLERANCE = 1e-6


class CheckpointMetaError(Exception):
    pass


@dataclass(frozen=True)
class CheckpointMeta:
    name: str
    scene: str
    seed: int
    created_at: str  # ISO 8601
    source: str  # "at:<id>" or "scenario:<id>/<step>"
    game_commit: str | None
    state: Mapping[str, JsonValue] = field(default_factory=dict)


class _MetaModel(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    format: str = Field(pattern=f"^{META_FORMAT}$")
    name: str
    scene: str
    seed: int
    created_at: str
    source: str
    game_commit: str | None
    state: dict[str, JsonValue]


def dump_meta(meta: CheckpointMeta) -> str:
    data = {
        "format": META_FORMAT,
        "name": meta.name,
        "scene": meta.scene,
        "seed": meta.seed,
        "created_at": meta.created_at,
        "source": meta.source,
        "game_commit": meta.game_commit,
        "state": dict(meta.state),
    }
    return json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def load_meta(text: str) -> CheckpointMeta:
    try:
        model = _MetaModel.model_validate_json(text)
    except ValidationError as error:
        raise CheckpointMetaError(str(error)) from None
    return CheckpointMeta(
        name=model.name,
        scene=model.scene,
        seed=model.seed,
        created_at=model.created_at,
        source=model.source,
        game_commit=model.game_commit,
        state=dict(model.state),
    )


def differences(
    saved: Mapping[str, JsonValue], now: Mapping[str, JsonValue]
) -> dict[str, tuple[JsonValue, JsonValue]]:
    """Paths whose value differs. A path missing on one side counts as a difference."""
    out: dict[str, tuple[JsonValue, JsonValue]] = {}
    for path in sorted(set(saved) | set(now)):
        before, after = saved.get(path), now.get(path)
        if path not in saved or path not in now or not same(before, after):
            out[path] = (before, after)
    return out


def same(left: JsonValue, right: JsonValue) -> bool:
    """Equal values; numbers within a millionth (positions travel as text and back)."""
    if isinstance(left, bool) or isinstance(right, bool):
        return left is right
    if isinstance(left, int | float) and isinstance(right, int | float):
        return math.isclose(left, right, rel_tol=0, abs_tol=_TOLERANCE)
    if isinstance(left, list) and isinstance(right, list):
        return len(left) == len(right) and all(same(a, b) for a, b in zip(left, right, strict=True))
    if isinstance(left, dict) and isinstance(right, dict):
        return left.keys() == right.keys() and all(same(left[k], right[k]) for k in left)
    return left == right
