"""More tapes from one recording (PM 11/27; the G3 funnel: every miss was "not reached", and
each tape reached other bugs). A variant is the recording's inputs from frame K on moved by
d frames; played on the same version, the game's own prints of that play and the varied
inputs make a new recording, as a person or the bot would have made it.

Pure: tape texts in, a tape text out. Playing the variant is ``geckotch derive``.
"""

from __future__ import annotations

import json

from core.tape.perturb import PerturbError

KEPT_FROM_PLAY = ("fp", "watch", "focus")  # what the play of the variant wrote of its own


def varied(tape_text: str, *, after: int, by: int) -> str:
    """The tape with every input at or after frame ``after`` moved ``by`` frames."""
    if by == 0:
        raise PerturbError("a variant moves its inputs by at least one frame")
    out: list[str] = []
    for line in tape_text.splitlines(keepends=True):
        data = _json(line)
        frame = data.get("f") if data is not None else None
        if data is not None and data.get("k") == "ev" and isinstance(frame, int) and frame >= after:
            data["f"] = max(after, frame + by)
            line = json.dumps(data, ensure_ascii=False) + "\n"
        out.append(line)
    return "".join(out)


def derived_tape(variant: str, played: str, *, source: str, after: int, by: int) -> str:
    """The new recording: the variant's head (marked as derived), window and inputs, the
    play's own prints and watcher lines, and the variant's end line."""
    head: dict[str, object] | None = None
    kept: list[str] = []
    end = ""
    for line in variant.splitlines(keepends=True):
        data = _json(line)
        if data is None:
            continue
        if data.get("k") == "head":
            head = {**data, "derived": {"from": source, "after": after, "by": by}}
        elif data.get("k") in ("win", "ev"):
            kept.append(line if line.endswith("\n") else line + "\n")
        elif data.get("k") == "end":
            end = line if line.endswith("\n") else line + "\n"
    for line in played.splitlines(keepends=True):
        data = _json(line)
        if data is not None and data.get("k") in KEPT_FROM_PLAY:
            kept.append(line if line.endswith("\n") else line + "\n")
    if head is None or not end:
        raise PerturbError("the variant has no head or no end line")
    return json.dumps(head, ensure_ascii=False) + "\n" + "".join(kept) + end


def plan_variants(*, end: int, count: int, step: int) -> list[tuple[int, int]]:
    """``count`` branch points spread over the tape, each moving its inputs ``step``
    frames, later and earlier in turn."""
    return [(end * i // (count + 1), step if i % 2 else -step) for i in range(1, count + 1)]


def _json(line: str) -> dict[str, object] | None:
    try:
        data = json.loads(line)
    except ValueError:
        return None
    return data if isinstance(data, dict) else None
