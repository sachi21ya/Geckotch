"""Leaving the menus with no knowledge of the game (PM 11/27; the boot measure: a bot from the
game's start left the first menu in neither public game).

From the buttons that can be pressed now (the probe's ``ui.targets``: name, words, place),
the next to press: words that move a play forward first, words that leave it or wander
(settings, credits) last, quitting never, and a button not pressed yet before one that was.
Rules only, no model (cost and speed); a model may be added for the games these miss.
Pure.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

FORWARD = (
    "start", "play", "new game", "continue", "next", "ok", "yes", "begin", "enter", "go",
    "resume", "accept", "confirm", "skip", "press", "はじめ", "始め", "スタート", "つづき",
    "続き", "続け", "次", "決定", "はい", "ok", "開始", "進む", "スキップ", "ゲーム",
)  # fmt: skip
WANDER = (
    "option", "setting", "credit", "config", "language", "sound", "audio", "graphic",
    "control", "help", "about", "back", "cancel", "no", "設定", "オプション", "クレジット",
    "言語", "戻る", "キャンセル", "いいえ", "ヘルプ",
)  # fmt: skip
NEVER = ("quit", "exit", "終了", "やめる", "ゲームを終わる")


@dataclass(frozen=True)
class Target:
    name: str  # the button's path from the root (what click:<name> presses)
    text: str
    x: float
    y: float


def choose_target(targets: Sequence[Target], pressed: Mapping[str, int]) -> str | None:
    """The name of the button to press next; None when only quitting is left, or nothing."""
    best: tuple[int, int, int, str] | None = None
    for index, target in enumerate(targets):
        words = f"{target.text} {target.name.rsplit('/', 1)[-1]}".lower()
        if any(word in words for word in NEVER):
            continue
        kind = (
            2 if any(w in words for w in FORWARD) else 0 if any(w in words for w in WANDER) else 1
        )
        rank = (kind, -pressed.get(target.name, 0), -index, target.name)
        if best is None or rank > best:
            best = rank
    return best[3] if best is not None else None
