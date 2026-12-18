"""The note a person pastes into an X DM or a mail when D failed (ADR-0148).

What ran where and how it ended, in seven lines: Geckotch's version and the OS, Godot's and
Claude Code's versions, the exit code and the stage D stopped at, and the first line of the
error, with git archive's warning line beside it when git warned (git LFS files
missing). No game code and no file contents go in, and every path under a home folder is written
with ``~`` (the person's name is in it). Nothing is sent anywhere: the person pastes it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from core.i18n import Msg, t

ERROR_HEAD = 160  # characters of the error's first line

# a folder with a person's name in it: Windows' Users, Linux's home, macOS' Users; only at a
# path's start (a drive, or a slash with no word before it), so res://scenes/home/ stays
_USERS = re.compile(
    r"(?i)(?:\b[a-z]:[\\/]|(?<![\w.:/\\-])[\\/])(?:users|home)[\\/][^\\/\s:*?\"<>|\uff09)]+"
)


@dataclass(frozen=True)
class FailFacts:
    version: str | None  # Geckotch's commit; None when it could not be learned
    system: str | None
    godot: str | None
    claude: str | None
    code: int | None  # None when the run vanished without its end
    stage: str  # worded
    error: str
    warned: str = ""  # git archive's warning line, said before


def hide_home(text: str, home: str) -> str:
    """``home`` and any users' folder, in either slash and any case, written ``~``."""
    if home.strip("\\/"):
        for form in {home.rstrip("\\/"), home.rstrip("\\/").replace("\\", "/")}:
            text = re.sub(re.escape(form), "~", text, flags=re.IGNORECASE)
    return _USERS.sub("~", text)


def fail_note(facts: FailFacts, *, home: str) -> list[str]:
    unknown = t(Msg.FAIL_NOTE_UNKNOWN)

    def said(value: object) -> str:
        return unknown if value is None or value == "" else str(value)

    lines = [
        t(Msg.FAIL_NOTE_TOP),
        t(Msg.FAIL_NOTE_VERSION, version=said(facts.version), system=said(facts.system)),
        t(Msg.FAIL_NOTE_TOOLS, godot=said(facts.godot), claude=said(facts.claude)),
        t(Msg.FAIL_NOTE_END, code=said(facts.code), stage=facts.stage),
        t(Msg.FAIL_NOTE_ERROR_WARNED, error=_head(facts.error), warned=facts.warned)
        if facts.warned
        else t(Msg.FAIL_NOTE_ERROR, error=_head(facts.error)),
        t(Msg.FAIL_NOTE_BOTTOM),
        t(Msg.FAIL_NOTE_PASTE),
    ]
    return [hide_home(line, home) for line in lines]


def _head(error: str) -> str:
    first = next((line.strip() for line in error.splitlines() if line.strip()), "")
    return first if len(first) <= ERROR_HEAD else first[:ERROR_HEAD] + "…"
