"""One Unity Library kept per game between two D runs, the next D's import starting from it
(ADR-0161 addendum 10). It sits in NightPlay's working folder, outside the game's tree; Unity's
version and the editor must match, or it is thrown away."""

from __future__ import annotations

import hashlib
import shutil
import time
from collections.abc import Callable
from pathlib import Path

from core.i18n import Msg, t
from core.ports_loop import VersionPort, WarmLibraryPort

FOLDER = "unity-library"
LIMIT_GB = 10.0  # a Library past this is not kept
UNUSED_DAYS = 30  # another game's kept Library unused this long is deleted


def warm_home(root: Path, top: Path, inside: str) -> Path:
    """The game's kept Library's folder under NightPlay's working folder ``root``."""
    key = f"{top.resolve().as_posix()}|{inside}".encode()
    return root / FOLDER / f"{top.name}-{hashlib.sha1(key).hexdigest()[:8]}"


def warm_start(
    versions: VersionPort, game: Path, home: Path | None, echo: Callable[[str], None]
) -> None:
    """The kept Library into ``game`` before its import, when there is one for this Unity."""
    if home is None or not isinstance(versions, WarmLibraryPort):
        return
    if versions.warm(game, home):
        echo(t(Msg.UNITY_WARM_USED, path=str(home)))


def warm_keep(versions: VersionPort, home: Path | None) -> None:
    """The last good Library of this D kept for the next one, before D deletes its trees;
    other games' kept Libraries unused for ``UNUSED_DAYS`` deleted."""
    if home is None or not isinstance(versions, WarmLibraryPort):
        return
    versions.keep(home, int(LIMIT_GB * 1024**3))
    _sweep(home)


def _sweep(home: Path) -> None:
    from apps.cli.diff_runs import long_path  # diff_runs imports write, which imports this

    old = time.time() - UNUSED_DAYS * 86400
    for other in home.parent.iterdir() if home.parent.is_dir() else []:
        if other != home and other.is_dir() and _used(other) < old:
            shutil.rmtree(long_path(other), ignore_errors=True)


def _used(folder: Path) -> float:
    try:
        return folder.stat().st_mtime
    except OSError:
        return 0.0
