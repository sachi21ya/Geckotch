"""What ``nightplay doctor`` says (PM 11/27, ADR-0102): one line a check.

✓ fine; △ it works, but worth a look (with how); ✗ it is in the way (with how to put it
right). The person pastes the output into a DM when they are stuck, so the home folder is
shown as ~ (their Windows name stays on their PC) and the last line says it can be pasted
as it is. Nothing is sent anywhere.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from core.i18n import Msg, t

Mark = Literal["ok", "warn", "bad"]
SIGNS: dict[str, str] = {"ok": "✓", "warn": "△", "bad": "✗"}
GIB = 1024**3
FREE_BAD = 5 * GIB  # below this the check's clone and its runs do not fit
FREE_WARN = 20 * GIB
PYTHON = (3, 12)


@dataclass(frozen=True)
class Line:
    mark: Mark
    name: str
    seen: str  # what was found
    fix: str = ""  # how to put it right (△, ✗)


def render(lines: Sequence[Line], *, home: str) -> list[str]:
    out = []
    for line in lines:
        text = t(
            Msg.DOCTOR_LINE, sign=SIGNS[line.mark], name=line.name, seen=_hide(line.seen, home)
        )
        if line.mark != "ok" and line.fix:
            text += " → " + t(Msg.DOCTOR_FIX, fix=_hide(line.fix, home))
        out.append(text)
    return [*out, t(Msg.DOCTOR_PASTE)]


def _hide(text: str, home: str) -> str:
    if not home:
        return text
    for form in {home, home.replace("\\", "/")}:
        text = text.replace(form, "~")
    return text


def exit_code(lines: Sequence[Line]) -> int:
    return 1 if any(line.mark == "bad" for line in lines) else 0


def python_ok(version: tuple[int, int]) -> bool:
    return version >= PYTHON


def godot_version_ok(text: str) -> bool:
    return text.strip().startswith("4.")


def free_mark(free: int) -> Mark:
    if free < FREE_BAD:
        return "bad"
    return "warn" if free < FREE_WARN else "ok"


def is_dubious(git_said: str) -> bool:
    """git refused a folder another Windows user owns (the person's install, 11/27)."""
    return "dubious ownership" in git_said


def windows_libraries(text: str) -> list[str]:
    """The paths the ``[libraries]`` section of a .gdextension names for Windows (keys
    ``windows``, ``windows.debug.x86_64``, ...), in their order. Godot loads one of them; when
    none is there, the extension's classes are missing and the game's scenes do not load
    (reia, gk-g3b 11/27)."""
    out: list[str] = []
    section = ""
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith((";", "#")):
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1].strip()
            continue
        key, sep, value = line.partition("=")
        if section != "libraries" or not sep or not key.strip().startswith("windows"):
            continue
        value = value.strip()
        if value[:1] in "\"'" and value[:1] and value[:1] in value[1:]:
            value = value[1 : value.index(value[0], 1)]
        if value:
            out.append(value)
    return out
