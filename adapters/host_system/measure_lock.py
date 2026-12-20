"""MeasureLockPort on a PC shared with NightPlay's own measuring (PM 11/27, rc7).

There, Godot runs one at a time under the measuring lock in the folder ``NIGHTPLAY_LOCK_DIR``
names (team/machine-share.md). The page's recording and check ran Godot without it, so a
measuring script that found the lock free took it in the middle of a recording (a trial
game, 11/27 14:47). Now they wait their turn the way lock-take.sh does: a ticket in
``lock-queue/`` named by when the wait began, touched while waiting (one untouched for
``stale_s`` is a stopped waiter's and is removed); only the oldest ticket takes the lock,
and never while Blender's ``render.lock`` is there (that one is only read). The lock says
who holds it, since when and until about when; it goes when the run ends.

On a tester's PC the variable is not there and nothing of this happens (``lock_from_env``).
"""

from __future__ import annotations

import os
import secrets
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path

from core.ports import ClockPort

LOCK_DIR_ENV = "NIGHTPLAY_LOCK_DIR"
LOCK = "measure.lock"
RENDER = "render.lock"
QUEUE = "lock-queue"
POLL_S = 30.0  # lock-take.sh's
STALE_S = 300.0
RETURN_IN = timedelta(minutes=20)  # a recording is 10 minutes at most, a check about 15


class QueuedMeasureLock:
    def __init__(
        self, folder: Path, clock: ClockPort, *, poll_s: float = POLL_S, stale_s: float = STALE_S
    ) -> None:
        self._folder = folder
        self._clock = clock
        self._poll_s = poll_s
        self._stale_s = stale_s

    @contextmanager
    def hold(
        self, owner: str, *, waiting: Callable[[str], None], minutes: int | None = None
    ) -> Iterator[None]:
        queue = self._folder / QUEUE
        queue.mkdir(parents=True, exist_ok=True)
        name = f"{int(time.time() * 1000):013d}-py{os.getpid()}-{secrets.randbelow(32768)}"
        ticket = queue / f"{name}.ticket"
        # lock-take.sh reads a ticket's second line "minutes: N"; none is a long ticket (rc12)
        said = owner + "\n" + (f"minutes: {minutes}\n" if minutes is not None else "")
        ticket.write_text(said, encoding="utf-8", newline="\n")
        lock, render = self._folder / LOCK, self._folder / RENDER
        text = ""
        try:
            while True:
                self._touch(ticket, said)
                if render.exists():
                    waiting(_said(render))
                elif self._first(queue) == ticket and self._take(lock, owner):
                    if not render.exists():
                        text = lock.read_text(encoding="utf-8")
                        break
                    lock.unlink(missing_ok=True)  # a render that began just now goes first
                else:
                    waiting(_said(lock) if lock.exists() else _said(self._first(queue)))
                self._clock.sleep(self._poll_s)  # a condition wait: the files are looked at again
        finally:
            ticket.unlink(missing_ok=True)
        try:
            yield
        finally:
            try:
                if lock.read_text(encoding="utf-8") == text:  # still ours
                    lock.unlink()
            except OSError:
                pass

    def _take(self, lock: Path, owner: str) -> bool:
        now = self._clock.now().astimezone()
        text = (f"owner: {owner}\nstarted: {now:%Y-%m-%d %H:%M:%S}\n"
                f"what: the page's run (Godot, one at a time)\n"
                f"return by: {now + RETURN_IN:%Y-%m-%d %H:%M}\n")  # fmt: skip
        try:
            with lock.open("x", encoding="utf-8", newline="\n") as out:
                out.write(text)
        except FileExistsError:
            return False
        return True

    def _first(self, queue: Path) -> Path | None:
        now = time.time()
        for ticket in sorted(queue.glob("*.ticket")):
            try:
                stale = now - ticket.stat().st_mtime > self._stale_s
            except OSError:
                continue
            if stale:
                ticket.unlink(missing_ok=True)
                continue
            return ticket
        return None

    @staticmethod
    def _touch(ticket: Path, said: str) -> None:
        try:
            os.utime(ticket)
        except OSError:  # removed as stale by another waiter: back in its place
            ticket.write_text(said, encoding="utf-8", newline="\n")


def _said(path: Path | None) -> str:
    """The first line of a lock or a ticket, as it says who: "" when unreadable."""
    if path is None:
        return ""
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return ""
    return lines[0].removeprefix("owner:").strip() if lines else ""


def lock_from_env(
    environ: Mapping[str, str], clock: ClockPort | None = None
) -> QueuedMeasureLock | None:
    folder = environ.get(LOCK_DIR_ENV, "").strip()
    if not folder:
        return None
    if clock is None:
        from adapters.clock_system import SystemClock

        clock = SystemClock()
    return QueuedMeasureLock(Path(folder), clock)


__all__ = ["LOCK_DIR_ENV", "QueuedMeasureLock", "lock_from_env"]
