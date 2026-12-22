"""What the last ``nightplay setup`` said, kept beside NightPlay itself.

A setup that stops says why on the screen, but that line is gone once the window closes. So
setup keeps its exit code and lines here, and ui, twin and the MCP, finding no settings, say
to run setup first and repeat the reason the last one stopped (PM 11/27: the user's install
stopped and ``nightplay ui`` said only that the settings were missing).
"""

from __future__ import annotations

from contextlib import suppress
from pathlib import Path

from apps.cli.godot_project import GLUE_FOLDER, settings_file
from apps.cli.init import IGNORED, NIGHTPLAY
from core.i18n import Msg, t

NAME = "setup-last.txt"
NOTE = NIGHTPLAY / NAME  # when setup found no game: beside NightPlay itself


def note_of(game: Path | None) -> Path:
    r"""Where the last setup's note is: the game's nightplay\ (where the page sends people,
    PM 11/27), or beside NightPlay when no game was found."""
    return game / GLUE_FOLDER / NAME if game is not None else NOTE


def remember(code: int, lines: list[str], note: Path = NOTE) -> None:
    with suppress(OSError):  # a note that cannot be written only loses the reason for later
        note.parent.mkdir(parents=True, exist_ok=True)
        note.write_text(f"{code}\n" + "\n".join(lines) + "\n", encoding="utf-8")
        ignore = note.parent / ".gitignore"  # a game's nightplay\ a stopped setup made: git
        if note != NOTE and note.parent.name == GLUE_FOLDER and not ignore.exists():
            ignore.write_text(IGNORED, encoding="utf-8")  # leaves the note out (addendum 34)


def last_stop(note: Path = NOTE) -> str | None:
    """The last line of a setup that stopped; None when it went through or never ran."""
    try:
        code, *lines = note.read_text(encoding="utf-8").splitlines()
    except (OSError, ValueError):
        return None
    said = [line for line in lines if line.strip()]
    return said[-1] if code.strip() != "0" and said else None


def no_setup(game: Path, note: Path | None = None) -> str:
    command = f'uv run --no-dev --project "{NIGHTPLAY}" nightplay setup "{game}"'
    text = t(Msg.SETUP_FIRST, path=str(settings_file(game)), command=command)
    reason = last_stop(note) if note is not None else last_stop(note_of(game)) or last_stop(NOTE)
    return text + ("\n" + t(Msg.SETUP_LAST_STOP, reason=reason) if reason else "")
