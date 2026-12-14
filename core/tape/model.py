"""The Geckotch tape (ADR-0064): a person's play as raw input events, one JSON line each.

The first line (the head) is written by NightPlay before the game starts writing: where
the play starts, which values the prints hold, the game's settings. The game then adds
events ("ev"), prints of the state every few frames ("fp"), what the watchers saw
("watch"), focus changes ("focus"), and how the recording went ("end"). A replay writes
the same kinds of line to a tape of its own, plus how many events it put in ("play").
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, TypeAdapter, ValidationError

FORMAT = "geckotch/tape@1"
RATIO_LOW = 0.97  # game time / real time while a person plays (redteam-14 G1)
RATIO_HIGH = 1.03
SLOW_SHARE = 0.01  # frames slower than 25 ms, at most this share
EVENTS_SHOWN = 20  # events listed with a difference
UNCOMPARED_KINDS = frozenset({"screen"})
SCALE_TOLERANCE = 1e-4  # the window's stretch scale, as Godot writes it


class TapeError(Exception):
    """A tape NightPlay cannot read; the message says which line."""


@dataclass(frozen=True)
class TapeHead:
    kind: Literal["person", "bot"]
    start: str  # the checkpoint the play starts from (game/dev/checkpoints.gd)
    seed: int
    fps: int
    every: int  # a print every this many frames
    paths: tuple[str, ...]  # the state paths a print holds
    watches: tuple[tuple[str, str], ...]  # (name, Godot expression), read as watch.<name>
    settings: Mapping[str, JsonValue]  # what the game's settings were when the play began
    game_commit: str | None
    created_at: str


@dataclass(frozen=True)
class TapeEvent:
    frame: int  # the frame it reached the game before
    cls: str
    data: str  # base64 of var_to_bytes of its stored properties
    text: str  # InputEvent.as_text(), for people


@dataclass(frozen=True)
class Fingerprint:
    frame: int
    values: Mapping[str, JsonValue]


@dataclass(frozen=True)
class WatchSeen:
    frame: int
    kind: str
    name: str


@dataclass(frozen=True)
class TapeEnd:
    frames: int
    real_s: float
    slow_frames: int
    max_frame_ms: float
    mid_frame_events: int  # events that reached the game inside a frame, not before one
    why: str
    dropped_ms: float = 0.0  # hitches not caught up (the clock started again after them)


@dataclass(frozen=True)
class PlayCount:
    injected: int
    dispatched: int
    frames_off: tuple[int, ...]  # frames where the game got other events than were put in

    @property
    def clean(self) -> bool:
        return not self.frames_off and self.injected == self.dispatched


@dataclass(frozen=True)
class TapeWindow:
    """The game window when the tape began: Godot scales mouse motion by the stretch before
    the game sees it (viewport.cpp _make_input_local), so another size turns the view by
    another amount."""

    width: int
    height: int
    scale: float  # the root viewport's final transform, x scale

    def same_as(self, other: TapeWindow) -> bool:
        size = (self.width, self.height) == (other.width, other.height)
        return size and abs(self.scale - other.scale) <= SCALE_TOLERANCE


@dataclass(frozen=True)
class Tape:
    head: TapeHead
    events: tuple[TapeEvent, ...]
    fingerprints: tuple[Fingerprint, ...]
    watches: tuple[WatchSeen, ...]
    focus: tuple[tuple[int, bool], ...]
    end: TapeEnd | None
    play: PlayCount | None
    torn: bool  # the last line was cut off (the game stopped while writing)
    window: TapeWindow | None = None  # None: a tape from before the window line


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class _HeadLine(_Strict):
    k: Literal["head"]
    format: Literal["geckotch/tape@1"]
    kind: Literal["person", "bot"]
    start: str
    seed: int
    fps: int = Field(gt=0)
    every: int = Field(gt=0)
    paths: list[str]
    watches: list[tuple[str, str]]
    settings: dict[str, JsonValue]
    game_commit: str | None
    created_at: str
    # A recording made from another (geckotch derive): where from and how it was moved
    derived: dict[str, JsonValue] | None = None


class _EventLine(_Strict):
    k: Literal["ev"]
    f: int = Field(ge=0)
    c: str
    p: str
    t: str = ""


class _PrintLine(_Strict):
    k: Literal["fp"]
    f: int = Field(ge=0)
    v: dict[str, JsonValue]


class _WatchLine(_Strict):
    k: Literal["watch"]
    f: int = Field(ge=0)
    e: dict[str, JsonValue]


class _FocusLine(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)
    k: Literal["focus"]
    f: int = Field(ge=0)
    focused: bool = Field(alias="in")


class _EndLine(_Strict):
    k: Literal["end"]
    frames: int = Field(ge=0)
    real_s: float = Field(ge=0)
    slow: int = Field(ge=0)
    max_ms: float = Field(ge=0)
    mid: int = Field(ge=0)
    dropped_ms: float = Field(default=0.0, ge=0)  # hitches the recording did not catch up
    why: str


class _PlayLine(_Strict):
    k: Literal["play"]
    injected: int = Field(ge=0)
    dispatched: int = Field(ge=0)
    off: list[int]


class _WindowLine(_Strict):
    k: Literal["win"]
    size: tuple[int, int]
    scale: float = Field(ge=0)


_Body = Annotated[
    _EventLine | _PrintLine | _WatchLine | _FocusLine | _EndLine | _PlayLine | _WindowLine,
    Field(discriminator="k"),
]
_BODY: TypeAdapter[_Body] = TypeAdapter(_Body)


def head_line(head: TapeHead) -> str:
    line = _HeadLine(
        k="head",
        format=FORMAT,
        kind=head.kind,
        start=head.start,
        seed=head.seed,
        fps=head.fps,
        every=head.every,
        paths=list(head.paths),
        watches=list(head.watches),
        settings=dict(head.settings),
        game_commit=head.game_commit,
        created_at=head.created_at,
    )
    return json.dumps(line.model_dump(mode="json"), ensure_ascii=False) + "\n"


def parse_tape(text: str) -> Tape:
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines:
        raise TapeError("line 1: the tape is empty")
    try:
        first = _HeadLine.model_validate_json(lines[0])
    except ValidationError as error:
        raise TapeError(f"line 1: not a tape head: {error}") from None
    head = TapeHead(
        kind=first.kind,
        start=first.start,
        seed=first.seed,
        fps=first.fps,
        every=first.every,
        paths=tuple(first.paths),
        watches=tuple((name, expr) for name, expr in first.watches),
        settings=first.settings,
        game_commit=first.game_commit,
        created_at=first.created_at,
    )
    events: list[TapeEvent] = []
    prints: list[Fingerprint] = []
    watches: list[WatchSeen] = []
    focus: list[tuple[int, bool]] = []
    end: TapeEnd | None = None
    play: PlayCount | None = None
    window: TapeWindow | None = None
    torn = False
    for number, line in enumerate(lines[1:], start=2):
        try:
            body = _BODY.validate_json(line)
        except ValidationError as error:
            if number == len(lines) and not _whole_json(line):
                torn = True  # the game stopped in the middle of this line
                break
            raise TapeError(f"line {number}: {error}") from None
        match body:
            case _EventLine():
                events.append(TapeEvent(body.f, body.c, body.p, body.t))
            case _PrintLine():
                prints.append(Fingerprint(body.f, body.v))
            case _WatchLine():
                watches.append(_watch(body))
            case _FocusLine():
                focus.append((body.f, body.focused))
            case _EndLine():
                end = TapeEnd(
                    body.frames,
                    body.real_s,
                    body.slow,
                    body.max_ms,
                    body.mid,
                    body.why,
                    body.dropped_ms,
                )
            case _PlayLine():
                play = PlayCount(body.injected, body.dispatched, tuple(body.off))
            case _WindowLine():
                window = TapeWindow(body.size[0], body.size[1], body.scale)
    return Tape(
        head, tuple(events), tuple(prints), tuple(watches), tuple(focus), end, play, torn, window
    )


def _whole_json(line: str) -> bool:
    try:
        json.loads(line)
    except ValueError:
        return False
    return True


def _watch(body: _WatchLine) -> WatchSeen:
    data = body.e.get("data")
    name = data.get("name") if isinstance(data, dict) else None
    return WatchSeen(body.f, str(body.e.get("kind", "")), str(name or ""))


@dataclass(frozen=True)
class Pace:
    ratio: float  # game time / real time
    slow_share: float
    max_frame_ms: float

    @property
    def ok(self) -> bool:
        return RATIO_LOW <= self.ratio <= RATIO_HIGH and self.slow_share <= SLOW_SHARE


def pace(tape: Tape) -> Pace | None:
    """How close to real time the recording ran; None when it has no end line."""
    end = tape.end
    if end is None or end.frames == 0 or end.real_s <= 0:
        return None
    game_s = end.frames / tape.head.fps
    return Pace(game_s / end.real_s, end.slow_frames / end.frames, end.max_frame_ms)


@dataclass(frozen=True)
class Agreement:
    same: bool
    compared: int  # prints that agreed
    first_frame: int | None
    keys: tuple[str, ...]  # the values that differ at first_frame
    events: tuple[TapeEvent, ...]  # the original's events since the last print that agreed
    reason: str | None  # "print", "missing", "watch"
    # (key, the original's value, the replay's) for each of ``keys``, as JSON: a changed
    # sound says which sound it became (ADR-0096)
    values: tuple[tuple[str, str, str], ...] = ()


def compare(original: Tape, replayed: Tape) -> Agreement:
    """Does ``replayed`` go through the same states as ``original``, print by print?"""
    theirs = {fp.frame: fp for fp in replayed.fingerprints}
    agreed = 0
    last_good = -1
    print_diff: tuple[int, tuple[str, ...], str] | None = None
    values: tuple[tuple[str, str, str], ...] = ()
    for fp in original.fingerprints:
        other = theirs.get(fp.frame)
        if other is None:
            print_diff = (fp.frame, (), "missing")
            break
        keys = tuple(
            sorted(
                k for k in {*fp.values, *other.values} if fp.values.get(k) != other.values.get(k)
            )
        )
        if keys:
            print_diff = (fp.frame, keys, "print")
            values = tuple((k, _json(fp.values.get(k)), _json(other.values.get(k))) for k in keys)
            break
        agreed += 1
        last_good = fp.frame
    watch_frame = _first_watch_difference(_compared(original.watches), _compared(replayed.watches))
    if print_diff is None and watch_frame is None:
        return Agreement(True, agreed, None, (), (), None)
    if watch_frame is not None and (print_diff is None or watch_frame < print_diff[0]):
        frame, keys, reason = watch_frame, (), "watch"
        values = ()
    else:
        assert print_diff is not None
        frame, keys, reason = print_diff
    since = max(last_good, -1)
    events = tuple(e for e in original.events if since < e.frame <= frame)[:EVENTS_SHOWN]
    return Agreement(False, agreed, frame, keys, events, reason, values)


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _compared(watches: tuple[WatchSeen, ...]) -> tuple[WatchSeen, ...]:
    """Screen samples are left out: a recording takes none, and headless runs cannot."""
    return tuple(w for w in watches if w.kind not in UNCOMPARED_KINDS)


def _first_watch_difference(
    ours: tuple[WatchSeen, ...], theirs: tuple[WatchSeen, ...]
) -> int | None:
    for mine, other in zip(ours, theirs, strict=False):
        if mine != other:
            return min(mine.frame, other.frame)
    if len(ours) != len(theirs):
        longer = ours if len(ours) > len(theirs) else theirs
        return longer[min(len(ours), len(theirs))].frame
    return None
