"""A tape as the way in to observe tests (ADR-0086).

A replay plays a recording up to frame N and stops; the entry tests then run in the same
game from that state, printing what they look at (np_observe.gd). Whether the replay went
through the recording's states up to N is one value of the run, ``np.tape.diverged_at``:
``null`` when it did, the frame of the first print that differs when it did not. A run
that diverged shows that value only; its tests ran in another state and are left out (PM
11/26, verification-plan.md 2612-2617). The judge (core/observe/compare.py) counts a
divergence on a branch as one difference, and a base that diverged as a base that did not
run. Each value that differed in that print follows it as a ``NP_TAPE_VALUE`` line, the
recorded and the replayed value (PM 11/28: which sound the steps became), for the reader;
the judge does not count them.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import replace

from core.observe.compare import TAPE_KEY, TAPE_VALUE
from core.tape.model import Tape, compare

__all__ = ["BEGIN", "END", "TAPE_KEY", "TAPE_VALUE", "VALUE_SHOWN", "EntryError", "Values",
           "check_frame", "cut_value", "diverged_at", "divergence", "entry_lines", "log_text",
           "until"]  # fmt: skip
BEGIN = "NP_ENTRY_BEGIN"  # entry.gd prints these around the entry tests' output
END = "NP_ENTRY_END"
EXIT = "NP_EXIT"
_KEPT = ("OBSERVE\t", "PASS ", "FAIL ")
Values = tuple[tuple[str, str, str], ...]  # (key, recorded, replayed), each as JSON
VALUE_SHOWN = 200  # characters of a recorded or replayed value shown; longer ones are cut


def cut_value(value: str, limit: int = VALUE_SHOWN) -> str:
    """``value``, or its first ``limit`` characters and an ellipsis (what a reader is shown)."""
    return value if len(value) <= limit else value[:limit] + "…"


class EntryError(Exception):
    """The entry cannot be made as asked (English, for logs)."""


def check_frame(tape: Tape, frame: int) -> None:
    """N must be a frame the recording ran."""
    end = tape.end
    if end is None:
        raise EntryError("the tape has no end line: the recording did not finish")
    if not 1 <= frame <= end.frames:
        raise EntryError(f"frame {frame} is not in the recording (1..{end.frames})")


def until(tape: Tape, frame: int) -> Tape:
    """The tape's prints and watches up to ``frame``."""
    return replace(
        tape,
        fingerprints=tuple(fp for fp in tape.fingerprints if fp.frame <= frame),
        watches=tuple(w for w in tape.watches if w.frame <= frame),
    )


def diverged_at(original: Tape, replayed: Tape, frame: int) -> int | None:
    """The first frame up to ``frame`` where the replay's states differ from the
    recording's, or None when they are the same."""
    return divergence(original, replayed, frame)[0]


def divergence(original: Tape, replayed: Tape, frame: int) -> tuple[int | None, Values]:
    """Where the replay first left the recording up to ``frame`` (None: it did not), and the
    values that differ in that print (none when a print was missing or a watch differed)."""
    agreement = compare(until(original, frame), until(replayed, frame))
    if agreement.same:
        return None, ()
    return agreement.first_frame, agreement.values


def entry_lines(output: str) -> tuple[str, ...] | None:
    """The entry tests' lines (values, PASS, FAIL) between entry.gd's marks; None when the
    tests never began."""
    lines = output.splitlines()
    if BEGIN not in lines:
        return None
    start = lines.index(BEGIN) + 1
    stop = lines.index(END, start) if END in lines[start:] else len(lines)
    return tuple(line.rstrip("\r") for line in lines[start:stop] if line.startswith(_KEPT))


def log_text(
    diverged: int | None, lines: Sequence[str], *, exit_code: int, values: Values = ()
) -> str:
    """One run's log as observe-judge reads it: the divergence first (with the values that
    differed there), the tests' lines when the tape reached N, the exit code last."""
    out = [f"OBSERVE\t{TAPE_KEY}\t{json.dumps(diverged)}"]
    if diverged is None:
        out += list(lines)
    else:
        out += [f"{TAPE_VALUE}{key}\t{recorded}\t{replayed}" for key, recorded, replayed in values]
    out.append(f"{EXIT} {exit_code}")
    return "\n".join(out) + "\n"
