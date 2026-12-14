"""Which Godot to use, from what was found (``nightplay setup``, ADR-0091). Pure.

Godot 4 only (NightPlay's add-on is for 4). The console build first: its output reaches the
log, the plain build's does not. Then the newest version. Among equals, the one found first
(the PATH is looked at first). A name with no version (``godot.exe`` on the PATH, scoop's)
comes after every named Godot 4, but is still taken when it is all there is.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from pathlib import PureWindowsPath

VERSION = re.compile(r"godot_v(\d+)\.(\d+)(?:\.(\d+))?", re.IGNORECASE)
CONSOLE = "_console"


def godot_version(name: str) -> tuple[int, int, int] | None:
    found = VERSION.search(name)
    if found is None:
        return None
    return int(found[1]), int(found[2]), int(found[3] or 0)


def choose_godot(found: Sequence[str]) -> str | None:
    ranked: list[tuple[tuple[int, int, tuple[int, int, int], int], str]] = []
    for order, path in enumerate(found):
        name = PureWindowsPath(path).name
        version = godot_version(name)
        if version is not None and version[0] != 4:
            continue
        console = CONSOLE in name.lower()
        rank = (int(version is not None), int(console), version or (0, 0, 0), -order)
        ranked.append((rank, path))
    return max(ranked)[1] if ranked else None
