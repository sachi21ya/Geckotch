"""The replay check's report (core/replay/check.py) added to a twin check as the page shows
it (PM 11/27): a tape that left the recording on the new version is one more changed value,
so it takes the same feedback marks; a stale tape is a note to record it again. The row
says each value that differed where it left, recorded and replayed (PM 11/28)."""

from __future__ import annotations

from dataclasses import replace

from core.i18n import Msg, t
from core.replay.check import ReplayReport, TapeState, TapeVerdict
from core.tape.entry import TAPE_KEY, cut_value
from core.ui.checks import Answer, Check, ValueRow

BRANCH = "replay"


def with_replay(check: Check, report: ReplayReport) -> Check:
    rows = tuple(
        ValueRow(branch=BRANCH, run=v.tape, key=", ".join(v.keys) or TAPE_KEY,
                 before=_before(v), after=_after(v), answer=Answer.REPLAY)
        for v in report.tapes
        if v.state is TapeState.DIVERGED
    )  # fmt: skip
    stale = tuple((v.tape, v.frame or 0) for v in report.tapes if v.state is TapeState.STALE)
    return replace(check, values=(*check.values, *rows), replay_tapes=len(report.tapes),
                   replay_diverged=report.diverged, replay_stale=stale)  # fmt: skip


def _before(verdict: TapeVerdict) -> str:
    if not verdict.values:  # a print missing, or a watch: no values to show
        return t(Msg.UI_REPLAY_BEFORE)
    shown = "；".join(f"{key} = {cut_value(recorded)}" for key, recorded, _ in verdict.values)
    return t(Msg.UI_REPLAY_BEFORE_VALUES, values=shown)


def _after(verdict: TapeVerdict) -> str:
    if not verdict.values:
        return t(Msg.UI_REPLAY_AFTER, frame=verdict.frame)
    shown = "；".join(f"{key} = {cut_value(replayed)}" for key, _, replayed in verdict.values)
    return t(Msg.UI_REPLAY_AFTER_VALUES, frame=verdict.frame, values=shown)
