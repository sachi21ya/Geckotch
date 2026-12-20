"""Whether a person played in a recording (a trial game 11/27): the window stayed open ten
minutes with nobody at it, the mouse drifting, and the tape was kept as a play.

Play is a key, a mouse button (the wheel too), a pad's button, a touch; or the mouse moving
far (mouse look, PM 11/27: a monitor screen is looked round with the mouse alone): its moves
adding up to more than a quarter of the window's width within 15 seconds. A mouse nobody
holds drifts by far less. A pad's stick is not counted (it drifts the same way).
"""

from __future__ import annotations

import json
import math
from collections.abc import Sequence

from core.tape.model import TapeEvent
from core.tape.variant import event_properties

MOTION = "InputEventMouseMotion"
DRIFT = frozenset({MOTION, "InputEventJoypadMotion"})
LOOK_WINDOW_S = 15.0
LOOK_SHARE = 0.25  # of the window's width, within LOOK_WINDOW_S
WIDTH = 1280  # a tape from before the window line


def played_frames(events: Sequence[TapeEvent], fps: int, width: int | None) -> list[int]:
    """The frames at which the person was playing, in order."""
    out = [event.frame for event in events if event.cls not in DRIFT]
    span = round(LOOK_WINDOW_S * fps)
    need = LOOK_SHARE * (width or WIDTH)
    moves: list[tuple[int, float]] = []
    total = 0.0
    for event in events:
        if event.cls != MOTION:
            continue
        moves.append((event.frame, _length(event.data)))
        total += moves[-1][1]
        while moves and moves[0][0] < event.frame - span:
            total -= moves.pop(0)[1]
        if total > need:
            out.append(event.frame)
    return sorted(out)


def idle_frames(text: str, fps: int) -> int:
    """How many frames the recording has run since the person last played (since its start
    when not yet), from the tape as written so far: its last print's frame less the last
    play's. Lines still being written are skipped."""
    last_print = 0
    width: int | None = None
    events: list[TapeEvent] = []
    for line in text.splitlines():
        try:
            data = json.loads(line)
        except ValueError:
            continue
        if not isinstance(data, dict):
            continue
        if data.get("k") == "win" and isinstance(data.get("size"), list) and data["size"]:
            width = int(data["size"][0])
        if not isinstance(data.get("f"), int):
            continue
        if data.get("k") == "fp":
            last_print = max(last_print, data["f"])
        elif data.get("k") == "ev":
            events.append(TapeEvent(data["f"], str(data.get("c", "")), str(data.get("p", "")), ""))
    played = played_frames(events, fps, width)
    return max(0, last_print - (played[-1] if played else 0))


def _length(data: str) -> float:
    moved = event_properties(data).get("relative")
    if isinstance(moved, tuple):
        return math.hypot(*moved)
    return 0.0


__all__ = ["DRIFT", "idle_frames", "played_frames"]
