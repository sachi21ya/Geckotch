"""``nightplay geckotch progress``: inputs a new version answers late (ADR-0099).

A tape is replayed on the base three times and on the new version twice (``geckotch
replay --repeat``); each replay keeps its frames beside it (``<replay>.tm.jsonl``). This
reads them and judges (core/observe/progress.py): an input both new replays answer beyond
the base's slowest, or no longer answer, is found; frames far slower than the base's are
told (stalls), not counted (PM 11/27). Writes the result as JSON to ``--out`` (or beside
the tape) and says it. Exit 0 judged, 2 a frames file that cannot be read.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from dataclasses import asdict
from pathlib import Path

from apps.cli.run import ExitCode
from core.i18n import Msg, t
from core.observe.progress import FrameMark, judge_progress, reactions, read_marks, stalls

SHOWN = 10  # stalls kept in the result


def execute_progress(
    tape: Path,
    base: Sequence[Path],
    head: Sequence[Path],
    *,
    echo: Callable[[str], None],
    out: Path | None = None,
) -> int:
    if not base or not head:
        echo(t(Msg.PROGRESS_NEEDS_BOTH))
        return ExitCode.DEFINITION
    try:
        olds = [_marks(path) for path in base]
        news = [_marks(path) for path in head]
    except (OSError, ValueError, KeyError) as error:
        echo(t(Msg.PROGRESS_UNREADABLE, detail=str(error).splitlines()[0]))
        return ExitCode.DEFINITION
    slow = judge_progress([reactions(run) for run in olds], [reactions(run) for run in news])
    stalled = stalls(olds, news)
    result = {
        "tape": tape.name,
        "found": bool(slow),
        "inputs": len(reactions(olds[0])),
        "slow": [{**asdict(one), "head": list(one.head)} for one in slow],
        "stalls": [asdict(one) for one in stalled[:SHOWN]],
        "stall_frames": len(stalled),
        "base": [path.name for path in base],
        "head": [path.name for path in head],
    }
    target = out or tape.with_name(tape.stem + ".progress.json")
    target.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    for one in slow:
        late = ", ".join("-" if h is None else str(h) for h in one.head)
        echo(t(Msg.PROGRESS_SLOW, frame=one.frame, what=t(WHAT[one.what]), base=one.base,
               head=late))  # fmt: skip
    echo(t(Msg.PROGRESS_DONE, inputs=result["inputs"], slow=len(slow), stalls=len(stalled),
           path=str(target)))  # fmt: skip
    return ExitCode.OK


WHAT = {"latency": Msg.PROGRESS_WHAT_LATENCY, "gap": Msg.PROGRESS_WHAT_GAP}


def _marks(path: Path) -> list[FrameMark]:
    marks = read_marks(path.read_text(encoding="utf-8"))
    if not marks:
        raise ValueError(f"{path}: no frames")
    return marks
