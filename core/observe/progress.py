"""Does the play keep moving (invent card i1-o1-r5, ADR-0099).

The miss: a replay goes through to its end and its last state is the old version's, yet on
the way the game grew very slow, froze a moment or let an input go unanswered. The
signal: a replay's frames (``<out>.tm.jsonl``, written by the add-on's tape each frame): the
frame's work time, the nodes, a print of the state and the inputs that reached the game.
For each input, the frames until the state changed (its latency) and from that change to
the next (its gap). The base's three replays of a tape give each input its usual reach,
like a seismograph that knows the ground's usual shaking; an input both new replays
answer beyond it (by more than ``margin`` frames), or no longer answer, is found. An
input the base answers only sometimes is left out. Frames far slower than the base's
slowest are told (stalls), not counted: the machine's own load moves them.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

WINDOW = 120  # frames an input has to make the state change: two seconds at 60 fps
MARGIN = 2  # frames beyond the base's slowest before an input counts as late
STALL_TIMES = 3.0  # a frame this many times the base's slowest at that frame ...
STALL_FLOOR_MS = 16.7  # ... and slower than a 60 fps frame is a stall


@dataclass(frozen=True)
class FrameMark:
    frame: int
    ms: float  # the frame's work (process and physics), not the wait for the clock
    nodes: int
    state: str  # a print of the state's values
    inputs: int  # input events that reached the game in this frame


@dataclass(frozen=True)
class Reaction:
    frame: int  # the frame its input reached the game
    latency: int | None  # frames until the state changed; None: not within the window
    gap: int | None  # frames from that change to the next; None: not within the window


@dataclass(frozen=True)
class Slow:
    frame: int
    what: Literal["latency", "gap"]
    base: int  # the base's slowest
    head: tuple[int | None, ...]  # each new replay's; None: it did not answer


@dataclass(frozen=True)
class Stall:
    frame: int
    base_ms: float  # the base's slowest at that frame
    head_ms: float  # the new replays' fastest at that frame


def read_marks(text: str) -> list[FrameMark]:
    marks = []
    for line in text.splitlines():
        if line.strip():
            data = json.loads(line)
            marks.append(FrameMark(int(data["f"]), float(data["ms"]), int(data["n"]),
                                   str(data["h"]), int(data["i"])))  # fmt: skip
    return marks


def reactions(marks: Sequence[FrameMark], window: int = WINDOW) -> list[Reaction]:
    """Each frame with an input: when the state changed after it, then changed again."""
    state = {mark.frame: mark.state for mark in marks}
    found = []
    for mark in marks:
        if not mark.inputs:
            continue
        before = state.get(mark.frame - 1, mark.state)
        changed = _next_change(state, mark.frame, before, window)
        gap = None
        if changed is not None:
            after = _next_change(state, changed + 1, state[changed], window)
            gap = None if after is None else after - changed
        found.append(Reaction(mark.frame, None if changed is None else changed - mark.frame, gap))
    return found


def _next_change(state: dict[int, str], start: int, than: str, window: int) -> int | None:
    for frame in range(start, start + window + 1):
        if frame in state and state[frame] != than:
            return frame
    return None


def judge_progress(
    base: Sequence[Sequence[Reaction]], head: Sequence[Sequence[Reaction]], margin: int = MARGIN
) -> list[Slow]:
    """The inputs every new replay answers later than the base's slowest (or not at all)."""
    if not base or not head:
        return []
    by_run = [{r.frame: r for r in run} for run in [*base, *head]]
    frames = set(by_run[0]).intersection(*by_run[1:])
    found: list[Slow] = []
    for frame in sorted(frames):
        for what in ("latency", "gap"):
            olds = [getattr(run[frame], what) for run in by_run[: len(base)]]
            news = tuple(getattr(run[frame], what) for run in by_run[len(base) :])
            if any(old is None for old in olds):
                continue  # the base does not always answer: nothing to stand on
            top = max(olds)
            if all(new is None or new > top + margin for new in news):
                found.append(Slow(frame, what, top, news))
                break  # one finding an input
    return found


def stalls(base: Sequence[Sequence[FrameMark]], head: Sequence[Sequence[FrameMark]]) -> list[Stall]:
    """Frames every new replay spent far longer on than the base's slowest: told only."""
    if not base or not head:
        return []
    olds = [{m.frame: m.ms for m in run} for run in base]
    news = [{m.frame: m.ms for m in run} for run in head]
    frames = set(olds[0]).intersection(*olds[1:], *news)
    found = []
    for frame in sorted(frames):
        slowest = max(run[frame] for run in olds)
        fastest = min(run[frame] for run in news)
        if fastest > max(slowest * STALL_TIMES, STALL_FLOOR_MS):
            found.append(Stall(frame, slowest, fastest))
    return found
