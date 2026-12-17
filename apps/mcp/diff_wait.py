"""When to call diff_status again, from the stage D's log has reached (the writer
ended at 1.6 minutes and Claude Code came back at 9). The stages are D's own lines in its log:
the writer starts (diff.writing), it ends (write.done), the gate ends (write.gate_done), the
runs start (diff.running). Each line is matched as the i18n resources write it."""

from __future__ import annotations

from apps.cli.fail_note import line_pattern
from core.i18n import Msg, t

# seconds to wait at each stage (ADR-0146 addendum 4): the writer can end any time after a
# minute or so, the gate is one short Godot run, the runs are a minute or more each
STAGES: tuple[tuple[Msg, Msg, int], ...] = (
    (Msg.DIFF_WRITING, Msg.GECKOTCH_DIFF_STAGE_WRITER, 30),
    (Msg.WRITE_DONE, Msg.GECKOTCH_DIFF_STAGE_GATE, 30),
    (Msg.WRITE_GATE_DONE, Msg.GECKOTCH_DIFF_STAGE_RUNS, 60),
    (Msg.DIFF_RUNNING, Msg.GECKOTCH_DIFF_STAGE_RUNS, 60),
)
START_SECONDS = 20  # the copies and the diff, before the writer starts


def ask_again(log: str) -> str:
    """The line telling Claude Code when to call diff_status again."""
    patterns = [(line_pattern(key), stage, seconds) for key, stage, seconds in STAGES]
    for line in reversed(log.splitlines()):
        for pattern, stage, seconds in patterns:
            if pattern.match(line.strip()):
                return t(Msg.GECKOTCH_DIFF_ASK_AGAIN, stage=t(stage), seconds=seconds)
    return t(Msg.GECKOTCH_DIFF_ASK_AGAIN, stage=t(Msg.GECKOTCH_DIFF_STAGE_START),
             seconds=START_SECONDS)  # fmt: skip
