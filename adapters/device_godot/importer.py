"""Import a Godot project's resources in a fresh checkout (G7, ADR-0020).

A new git worktree has no import cache (game/.godot) and none of the files Godot
makes on import (translations, for example), so the game cannot start from it.
The eval copies the cache of an existing checkout first when it can, which makes
this step take seconds instead of a full import.

An import that ends with an exit code other than 0 is run once more (ADR-0041). A Godot
still there a while after its exit lines is stopped, and the import is done if what it
makes is all there (ADR-0041 addendum, 12/03).
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

from adapters.device_godot.launcher import godot_environment
from core.ports import RunEnvironmentError

IMPORT_CACHE = ".godot"
IMPORT_TIMEOUT_S = 900.0
MAX_IMPORT_PASSES = 4  # a fresh checkout settles on the third
LINGER_S = 20.0  # how long a Godot may stay after its exit lines (PM np-pm-3, 12/03)
POLL_S = 1.0  # how often the log is read while the import runs
# what the engine prints as it ends when anything is left (rc18 bde, 12/03: then it stayed)
EXIT_LINES = re.compile(rb"leaked at exit|still in use at exit")
DEST_FILES = re.compile(r"^dest_files=\[(.*)\]", re.MULTILINE)
# only Godot 4's own place: bde keeps a Godot 3 .import naming res://.import/, never written
RES_PATH = re.compile(r'"res://([.]godot/[^"]+)"')
ID_TABLE = Path(".godot") / "uid_cache.bin"


class _ImportExitedError(RunEnvironmentError):
    """Godot ended the import with an exit code other than 0."""


def seed_import_cache(game_dir: Path, source_game_dir: Path) -> bool:
    """Copy the import cache of another checkout if this one has none. True if copied."""
    target = game_dir / IMPORT_CACHE
    source = source_game_dir / IMPORT_CACHE
    if target.exists() or not source.is_dir():
        return False
    shutil.copytree(source, target)
    return True


def import_resources(
    executable: Path,
    game_dir: Path,
    log_file: Path,
    *,
    user_dir: Path,
    timeout_s: float = IMPORT_TIMEOUT_S,
    linger_s: float = LINGER_S,
    on_retry: Callable[[Path], None] | None = None,
) -> None:
    """Run ``godot --headless --import`` and wait for it; the output goes to ``log_file``.

    The import runs the game's editor plugins and tool scripts, which may write to
    user://; ``user_dir`` takes that instead of the real %APPDATA%.

    One import of a fresh checkout is not enough: the engine learns the ids of some
    resources only while it imports (those an importer of a plugin makes), and what
    refers to them by id is resolved by the import after that. A game started in
    between loads those by path, with errors of its own. So the import is repeated
    until the engine's table of ids stays as it is (ADR-0032).

    Godot 4.7.2 now and then crashes while it imports (an access violation, on one game)
    and imports the same checkout the next time. So an import that ends with an exit
    code other than 0 is run once more, from the start, over what it left (ADR-0041).
    Its log is copied aside first and ``on_retry`` is told where. A second failure, an
    import out of time and an engine that does not start stop as before.

    An editor plugin may write into project.godot while the import runs; the preparer
    puts the commit's back afterwards (ADR-0070).

    Godot now and then says its exit lines and does not end (rc18, bde, 12/03): it is
    stopped ``linger_s`` after them, and the pass counts as ended well only when every file
    the game's .import files name is there; otherwise it fails as an import out of time.
    """
    log_file.parent.mkdir(parents=True, exist_ok=True)
    limits = (timeout_s, linger_s)
    try:
        _settle(executable, game_dir, log_file, user_dir, limits)
    except _ImportExitedError:
        kept = _set_aside(log_file)
        if on_retry is not None:
            on_retry(kept)
        _settle(executable, game_dir, log_file, user_dir, limits)


def _settle(
    executable: Path, game_dir: Path, log_file: Path, user_dir: Path, limits: tuple[float, float]
) -> None:
    table = _id_table(game_dir)
    for turn in range(MAX_IMPORT_PASSES):
        _import_once(executable, game_dir, log_file, user_dir, limits, first=turn == 0)
        after = _id_table(game_dir)
        if after == table:
            return
        table = after


def _set_aside(log_file: Path) -> Path:
    """Copy the log of a failed import to the first free import-failed-<n>.log beside it."""
    n = 1
    while (kept := log_file.with_name(f"{log_file.stem}-failed-{n}{log_file.suffix}")).exists():
        n += 1
    shutil.copyfile(log_file, kept)
    return kept


def _id_table(game_dir: Path) -> bytes | None:
    """The engine's table of resource ids, as it is on disk; None before any import."""
    try:
        return (game_dir / ID_TABLE).read_bytes()
    except OSError:
        return None


def _import_once(
    executable: Path,
    game_dir: Path,
    log_file: Path,
    user_dir: Path,
    limits: tuple[float, float],
    *,
    first: bool,
) -> None:
    timeout_s, linger_s = limits
    command = [str(executable), "--headless", "--path", str(game_dir), "--import"]
    with log_file.open("wb" if first else "ab") as log:
        start = log.tell()  # a later pass appends: only its own lines count
        try:
            process = subprocess.Popen(
                command,
                stdout=log,
                stderr=subprocess.STDOUT,
                env=godot_environment(user_dir),
            )
        except OSError as error:
            raise RunEnvironmentError(f"cannot start Godot to import: {error}") from error
        code = _wait(process, log_file, start, timeout_s, linger_s)
    if code is _OUT_OF_TIME:
        raise RunEnvironmentError(f"Godot import did not finish in {timeout_s:.0f} s ({log_file})")
    if code is _LINGERED:
        if not _all_made(game_dir):
            raise RunEnvironmentError(
                f"Godot import did not finish: it stayed after its exit lines and what it makes"
                f" is not all there ({log_file})"
            )
        return
    if code != 0:
        raise _ImportExitedError(f"Godot import exited with {code} ({log_file})")


_OUT_OF_TIME, _LINGERED = "out of time", "stayed after its exit lines"


def _wait(
    process: subprocess.Popen[bytes], log_file: Path, start: int, timeout_s: float, linger_s: float
) -> int | str:
    """Its exit code, or why it was stopped (the process is gone either way)."""
    deadline = time.monotonic() + timeout_s
    said_at: float | None = None
    while True:
        if said_at is None and _said_exit(log_file, start):
            said_at = time.monotonic()
        limit = deadline if said_at is None else min(deadline, said_at + linger_s)
        try:
            return process.wait(timeout=max(0.0, min(POLL_S, limit - time.monotonic())))
        except subprocess.TimeoutExpired:
            if time.monotonic() >= limit:
                _kill_tree(process)
                return _LINGERED if said_at is not None else _OUT_OF_TIME


def _said_exit(log_file: Path, start: int) -> bool:
    try:
        with log_file.open("rb") as log:
            log.seek(start)
            return EXIT_LINES.search(log.read()) is not None
    except OSError:
        return False


def _all_made(game_dir: Path) -> bool:
    """Every file the game's .import files name (their dest_files) is there, and the table
    of ids is: what the import makes, read from what the import itself wrote."""
    if _id_table(game_dir) is None:
        return False
    for listed in game_dir.rglob("*.import"):
        if IMPORT_CACHE in listed.relative_to(game_dir).parts:
            continue
        found = DEST_FILES.search(listed.read_text(encoding="utf-8", errors="replace"))
        named = RES_PATH.findall(found.group(1)) if found else []
        if not all((game_dir / name).is_file() for name in named):
            return False
    return True


def _kill_tree(process: subprocess.Popen[bytes]) -> None:
    # The console executable on Windows starts the engine as a child process.
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(process.pid)], capture_output=True, check=False
        )
    process.kill()
    process.wait()
