"""Code the players never get, taken out when this Unity cannot compile it (ADR-0161 addendum
32): the files and their .meta out of the version's tree, recorded, and Unity's compile tried
once more. The writer's import takes them out of the version before (apps/cli/write.py) before
its manifest, so the gate's files check never counts them; the version after's tree loses the
same files, and its own when its first run does not compile (apps/cli/diff_judge.py)."""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path, PurePath

from core.i18n import Msg, t
from core.ports_loop import CompileError
from core.unity.editor_only import ASMDEF, droppable, error_files, in_diff
from core.unity.project import ASSETS

DROPPED = "dropped.json"  # beside a writer's import, or in D's place for the version after
PACKAGES = "Packages"


def drop_plan(log: Path, game: Path, tests: str) -> list[str] | None:
    """The files (the project's paths) to take out when every compiler error ``log`` says is in
    a file of ``game`` the players never get; None otherwise."""
    if not log.is_file():
        return None
    said = error_files(log.read_text("utf-8", "replace"))
    if said is None:
        return None
    files = [_inside(path, game) for path in said]
    if any(path is None or not (game / path).is_file() for path in files):
        return None
    listed = [path for path in files if path is not None]
    asmdefs = {found.relative_to(game).as_posix(): found.read_text("utf-8", "replace")
               for folder in (ASSETS, PACKAGES) if (game / folder).is_dir()
               for found in (game / folder).rglob(f"*{ASMDEF}")}  # fmt: skip
    return listed if droppable(listed, tests=tests, asmdefs=asmdefs) else None


def take_out(game: Path, files: Iterable[str]) -> None:
    for path in files:
        (game / path).unlink(missing_ok=True)
        (game / f"{path}.meta").unlink(missing_ok=True)


def keep(record: Path, files: Sequence[str], echo: Callable[[str], None]) -> None:
    """The files taken out, written down and said."""
    record.write_text(json.dumps({"files": list(files)}) + "\n", encoding="utf-8")
    echo(t(Msg.DIFF_EDITOR_DROPPED, files=", ".join(files)))


def kept(record: Path) -> list[str]:
    """The files a record says were taken out; none when there is no record."""
    try:
        data = json.loads(record.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    files = data.get("files") if isinstance(data, dict) else None
    return [path for path in files if isinstance(path, str)] if isinstance(files, list) else []


def runs_without(
    runs: Callable[[], list[Path]],
    log: Path,
    game: Path,
    tests: str,
    record: Path,
    echo: Callable[[str], None],
) -> list[Path]:
    """``runs``; when the first did not compile, and every error ``log`` says is in code the
    players never get, those files taken out of ``game`` and ``runs`` once more. Raises
    CompileError as ``runs`` does."""
    try:
        return runs()
    except CompileError:
        files = drop_plan(log, game, tests)
        if files is None:
            raise
    take_out(game, files)
    keep(record, files, echo)
    return runs()


def dropped_fields(records: Iterable[Path], changed: Path, inside: str) -> dict[str, object]:
    """The report's fields: the files taken out, each once, and those the change's diff
    (``changed``, D's changed.md) touches; ``inside``: the project's folder in the repository."""
    files = list(dict.fromkeys(path for record in records for path in kept(record)))
    diff = changed.read_text("utf-8", "replace") if changed.is_file() else ""
    return {"editor_dropped": files, "editor_dropped_in_diff": in_diff(files, diff, inside=inside)}


def _inside(path: str, game: Path) -> str | None:
    """A path the log said, as the project's; None for a full path outside the project."""
    if not PurePath(path).is_absolute():
        return path
    full, root = os.path.normcase(os.path.normpath(path)), os.path.normcase(str(game))
    if not full.startswith(root.rstrip("\\/") + os.sep):
        return None
    return Path(os.path.relpath(path, game)).as_posix()
