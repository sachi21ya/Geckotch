"""The recorded plays as the page lists them (PM 11/27, ADR-0093 addendum).

Each tape: when it was made, how long it plays, and the scenes it went through: the values
of its prints that name a scene (``watch.scene`` from the default geckotch.yaml, or any
``res://...tscn`` a print holds), in the order they came, each once. All tapes together
against the game's scene files: the scenes none went through are where recording next adds
reach. A game that builds its scenes in code has very few scene files, and counting them
says nothing of its reach; the tapes' length and the scenes they named are told instead.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from core.tape.model import Tape

SCENE_KEY = "watch.scene"
SCREEN_KEY = "watch.screen"  # np.screen(): the screen in view, for a game built in code
FEW_SCENES = 2  # this many scene files or fewer: the game builds its scenes in code
SUGGESTED = 3


@dataclass(frozen=True)
class TapeSummary:
    name: str
    created_at: str
    seconds: float | None  # None: the recording did not finish (no end line)
    scenes: tuple[str, ...]
    scenes_known: bool  # its prints named a scene at all
    screens: tuple[str, ...] = ()  # the screens in view it went through, each once


@dataclass(frozen=True)
class Advice:
    few: bool  # the game has too few scene files for scenes to measure its reach
    unvisited: list[str]
    suggest: list[str]
    seconds: float  # every tape's length together
    scenes_seen: int  # the scenes any tape went through
    screens_seen: int = 0  # the screens in view any tape went through


def summarize(name: str, tape: Tape) -> TapeSummary:
    head = tape.head
    seconds = tape.end.frames / head.fps if tape.end is not None and head.fps else None
    scenes: list[str] = []
    screens: list[str] = []
    known = False
    for fingerprint in tape.fingerprints:
        shown = _screen(fingerprint.values.get(SCREEN_KEY))
        if shown and shown not in screens:
            screens.append(shown)
        for key, value in fingerprint.values.items():
            if not _is_scene(key, value):
                continue
            known = True
            if value and value not in scenes:
                scenes.append(str(value))
    return TapeSummary(name, head.created_at, seconds, tuple(scenes), known, tuple(screens))


def _screen(value: object) -> str:
    """A print's screen in view as one label: its items joined, "" for none."""
    if isinstance(value, list):
        return " + ".join(str(item) for item in value)
    return value if isinstance(value, str) else ""


def _is_scene(key: str, value: object) -> bool:
    if key == SCENE_KEY:
        return isinstance(value, str)
    return isinstance(value, str) and value.startswith("res://") and value.endswith(".tscn")


def advise(scenes: Sequence[str], tapes: Sequence[TapeSummary]) -> Advice:
    seen = {scene for tape in tapes for scene in tape.scenes}
    screens = len({screen for tape in tapes for screen in tape.screens})
    seconds = sum(tape.seconds or 0.0 for tape in tapes)
    if len(scenes) <= FEW_SCENES:
        return Advice(True, [], [], seconds, len(seen), screens)
    unvisited = [scene for scene in scenes if scene not in seen]
    return Advice(False, unvisited, unvisited[:SUGGESTED], seconds, len(seen), screens)


def replay_word(state: str | None) -> str:
    """The latest check's replay of a tape, as the page says it: same, diverged, rerecord
    (the old version already leaves it: record it again), failed, or unchecked."""
    if state is None:
        return "unchecked"
    return "rerecord" if state == "stale" else state
