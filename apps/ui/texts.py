"""What the ``nightplay ui`` page says of a check, in the page's words (ADR-0090; from app.py,
which had reached 400 lines)."""

from __future__ import annotations

from core.i18n import Msg, t
from core.twin.report import Verdict
from core.twin.table import verdict_label
from core.ui.checks import Answer, Check, ValueRow
from core.ui.summary import summaries, summary_text

UNREACHED_SHOWN = 3  # changed functions named beside the heading
ANSWERS = {
    Answer.CHANGED: (Msg.UI_ANSWER_CHANGED, Msg.UI_REASON_CHANGED),
    Answer.INTENDED: (Msg.UI_ANSWER_INTENDED, Msg.UI_REASON_INTENDED),
    Answer.TUNING: (Msg.UI_ANSWER_TUNING, Msg.UI_REASON_TUNING),
    Answer.CONTROLLED: (Msg.UI_ANSWER_CONTROLLED, Msg.UI_REASON_CONTROLLED),
    Answer.REPLAY: (Msg.UI_ANSWER_REPLAY, Msg.UI_REASON_REPLAY),
}


def found_text(check: Check) -> str:
    """The count and how many values it is (rc12), with the explained differences beside it
    when there are any (rc11)."""
    counted = (t(Msg.UI_FOUND_VALUES, found=check.found, keys=check.found_keys) if check.found
               else t(Msg.UI_FOUND_COUNT, found=0))  # fmt: skip
    if not check.explained:
        return counted
    return t(Msg.UI_FOUND_EXPLAINED, found=counted, explained=check.explained,
             keys=check.explained_keys)  # fmt: skip


def unreached_text(check: Check) -> str:
    """Beside the heading when no run passed the changed code (rc12, PM 11/28): 0 is then not
    "unchanged", and a recording that goes there would show it. The changed functions when no
    run passed them; else the changed lines when the functions were passed but those lines not
    (rc13: open-rpg's collision commit, its function run 12 times and its line never). "" when
    neither is known."""
    if check.unreached:
        items = [t(Msg.UI_UNREACHED_ITEM, file=file, name=name) for file, name in check.unreached]
    elif check.unreached_lines:
        items = [t(Msg.UI_UNREACHED_LINE_ITEM, file=file, name=function, count=count)
                 if function is not None
                 else t(Msg.UI_UNREACHED_LINE_OUTSIDE, file=file, count=count)
                 for file, function, count in check.unreached_lines]  # fmt: skip
    else:
        return ""
    names = t(Msg.UI_LIST_SEP).join(items[:UNREACHED_SHOWN])
    if len(items) > UNREACHED_SHOWN:
        names += t(Msg.INIT_MORE, count=len(items) - UNREACHED_SHOWN)
    said = Msg.UI_UNREACHED_SOME if check.found else Msg.UI_UNREACHED
    return t(said, names=names, runs=check.reach_runs) + t(Msg.UI_UNREACHED_RECORD)


def why(value: ValueRow) -> str:
    """Why a value is not counted in the list ("" when it is)."""
    if value.counted:
        return ""
    if value.answer is not Answer.CHANGED:
        return t(ANSWERS[value.answer][1])
    return t(Msg.UI_NOT_COUNTED_VERDICT, verdict=verdict_text(value.verdict))


def verdict_text(verdict: str) -> str:
    try:
        return verdict_label(Verdict(verdict), geckotch=True)
    except ValueError:
        return verdict


def replay_text(check: Check) -> str:
    """The list's column for the replay check (PM 11/27)."""
    if check.replay_tapes is None:
        return t(Msg.UI_REPLAY_NOT_RUN)
    if check.replay_tapes == 0:
        return t(Msg.UI_REPLAY_NO_TAPES_SHORT)
    text = t(Msg.UI_REPLAY_COUNT, total=check.replay_tapes, diverged=check.replay_diverged)
    stale = len(check.replay_stale)
    return text + (t(Msg.UI_REPLAY_STALE_COUNT, stale=stale) if stale else "")


def detail_texts(check: Check) -> dict[str, object]:
    """The words of one check's detail beside its values (moved from app.py, try30 12/03)."""
    return {"found_text": found_text(check), "unreached_text": unreached_text(check),
            "notes": replay_notes(check),
            # each warning in one line (ADR-0119)
            "summaries": [summary_text(s) for s in summaries(check)]}  # fmt: skip


def replay_notes(check: Check) -> list[str]:
    if check.replay_tapes == 0:
        return [t(Msg.UI_REPLAY_NO_TAPES)]
    return [t(Msg.UI_REPLAY_RECORD_AGAIN, tape=tape, frame=frame)
            for tape, frame in check.replay_stale]  # fmt: skip
