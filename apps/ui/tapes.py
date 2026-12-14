"""The recorded plays behind the page (PM 11/27, ADR-0093 addendum).

Lists the game's tapes (``nightplay\\tapes``, not the replays beside them nor the ones set
aside) with core/tape/library.py's summary and the latest check's replay of each; the
game's scene files (as the sweep picks them) give the scenes no tape went through yet.
Deleting moves a tape and the files beside it (``<tape>.replay-*``) into
``tapes\\deleted``, so it can be put back; a name that is not a tape right in the folder
is refused.
"""

from __future__ import annotations

import shutil
from dataclasses import asdict
from pathlib import Path

from apps.cli.replay_check import REPLAY, tapes_of
from core.i18n import Msg, t
from core.observe.sweep import scenes_of
from core.replay.check import ReplayReadError, parse_report
from core.tape.library import Advice, advise, replay_word, summarize
from core.tape.model import TapeError, parse_tape

DELETED = "deleted"
TAPES = ("nightplay", "tapes")
WORDS = {
    "same": Msg.UI_TAPE_SAME,
    "diverged": Msg.UI_TAPE_DIVERGED,
    "rerecord": Msg.UI_TAPE_RERECORD,
    "failed": Msg.UI_TAPE_FAILED,
    "unchecked": Msg.UI_TAPE_UNCHECKED,
}


class RefusedError(Exception):
    pass


class TapeShelf:
    def __init__(self, game: Path, results: Path) -> None:
        self._game = game
        self._results = results

    @property
    def folder(self) -> Path:
        return self._game.joinpath(*TAPES)

    def listing(self) -> dict[str, object]:
        states = self._latest_replay()
        rows, summaries = [], []
        for path in tapes_of(self._game):
            try:
                summary = summarize(path.name, parse_tape(path.read_text(encoding="utf-8")))
            except (OSError, TapeError):
                rows.append({"name": path.name, "broken": True, "replay": "failed",
                             "replay_text": t(Msg.UI_TAPE_BROKEN)})  # fmt: skip
                continue
            summaries.append(summary)
            word = replay_word(states.get(path.name))
            rows.append({**asdict(summary), "scenes": list(summary.scenes),
                         "screens": list(summary.screens), "broken": False,
                         "length_text": _length(summary.seconds), "replay": word,
                         "at_text": summary.created_at[:16].replace("T", " "),
                         "replay_text": t(WORDS[word])})  # fmt: skip
        files = [p.relative_to(self._game).as_posix() for p in self._game.rglob("*.tscn")]
        advice = advise(scenes_of(files), summaries)
        return {"tapes": rows, "advice": asdict(advice), "advice_text": _advice_text(advice)}

    def delete(self, name: object) -> str:
        """Moves the tape ``name`` and the files beside it to ``tapes\\deleted``."""
        if (not isinstance(name, str) or not name.endswith(".jsonl") or ".replay-" in name
                or "/" in name or "\\" in name or name.startswith(".")):  # fmt: skip
            raise RefusedError(name)
        tape = self.folder / name
        if not tape.is_file() or tape.resolve().parent != self.folder.resolve():
            raise RefusedError(name)
        target = self.folder / DELETED
        target.mkdir(exist_ok=True)
        stem = tape.name.removesuffix(".jsonl")
        for one in [tape, *self.folder.glob(f"{stem}.replay-*")]:
            shutil.move(str(one), str(_free(target / one.name)))
        return t(Msg.UI_TAPE_DELETED, name=name, folder=str(target))

    def _latest_replay(self) -> dict[str, str]:
        reports = sorted((self._results / REPLAY).glob("*.json"))
        if not reports:
            return {}
        try:
            report = parse_report(reports[-1].read_text(encoding="utf-8"))
        except (OSError, ReplayReadError):
            return {}
        return {verdict.tape: verdict.state.value for verdict in report.tapes}


def _free(path: Path) -> Path:
    """``path``, or the first free ``<name>.<n>`` beside it (one deleted twice)."""
    n = 1
    found = path
    while found.exists():
        found = path.with_name(f"{path.name}.{n}")
        n += 1
    return found


def _length(seconds: float | None) -> str:
    if seconds is None:
        return "-"
    whole = round(seconds)
    return f"{whole // 60}:{whole % 60:02d}"


def _advice_text(advice: Advice) -> str:
    if advice.few:
        return t(Msg.UI_TAPE_FEW_SCENES, length=_length(advice.seconds),
                 scenes=advice.scenes_seen, screens=advice.screens_seen)  # fmt: skip
    if not advice.suggest:
        return t(Msg.UI_TAPE_ALL_SCENES)
    return t(Msg.UI_TAPE_SUGGEST, scenes=t(Msg.UI_LIST_SEP).join(advice.suggest),
             left=len(advice.unvisited))  # fmt: skip
