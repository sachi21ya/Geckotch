"""Shaken replays (PM 11/27): a recording played with a small change that should not change
where the play ends, and the last state compared across versions (``geckotch enter
--replay-only --perturb``). The funnel of G3 showed every miss was "not reached"; a shaken
play reaches nearby states the recording itself does not.

- ``shift+1`` / ``shift-1``: every input one frame later or earlier (none before frame 1).
- ``saveload@N``: the game saves and loads itself at frame N (``saveload``: the middle);
  it needs the game's own saver (np.saver, the glue).

Pure: the tape's text in, a shaken text or the last print out.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

from core.model import JsonValue

FINAL_KEY = "np.tape.final"  # the last print, as one value for observe-judge
_KIND = re.compile(r"^(?:shift(?P<shift>[+-]1)|saveload(?:@(?P<at>\d+))?)$")


class PerturbError(ValueError):
    """The kind is not one this version knows (English, for logs)."""


@dataclass(frozen=True)
class Perturb:
    name: str
    shift: int = 0
    saveload_at: int | None = None  # 0: the middle of the tape


def parse_perturb(text: str) -> Perturb:
    match = _KIND.match(text.strip())
    if match is None:
        raise PerturbError(f"unknown perturbation {text!r}: shift+1, shift-1, saveload[@N]")
    if match["shift"]:
        return Perturb(text, shift=int(match["shift"]))
    return Perturb(text, saveload_at=int(match["at"] or 0))


def shifted(tape_text: str, by: int) -> str:
    """The tape with every input event ``by`` frames later (earlier when negative)."""
    out: list[str] = []
    for line in tape_text.splitlines(keepends=True):
        try:
            data = json.loads(line)
        except ValueError:
            out.append(line)
            continue
        if isinstance(data, dict) and data.get("k") == "ev" and isinstance(data.get("f"), int):
            data["f"] = max(1, data["f"] + by)
            out.append(json.dumps(data, ensure_ascii=False) + "\n")
        else:
            out.append(line)
    return "".join(out)


def final_print(tape_text: str) -> dict[str, JsonValue] | None:
    """The values of the last print ("fp") of a tape; None when it has none."""
    last: dict[str, JsonValue] | None = None
    for line in tape_text.splitlines():
        try:
            data = json.loads(line)
        except ValueError:
            continue
        if isinstance(data, dict) and data.get("k") == "fp" and isinstance(data.get("v"), dict):
            last = data["v"]
    return last
