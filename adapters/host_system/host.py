"""Keep the processes NightPlay starts from being throttled by the system (ADR-0039).

Windows 11 gives every process a quality of service. A process without a window of its
own gets that of the window its ancestors own: in front, full speed; hidden or
minimized, the efficient cores of a hybrid CPU. Every Godot NightPlay starts is headless,
so the same measurement took 1.6 times as long whenever the terminal was not in front.

A process can be taken out of that (HighQoS), but the setting is not inherited: each
process needs it, and the console build of Godot is a wrapper that starts the engine as
its own child. So while a run lasts, a thread looks at the processes below this one and
tags those it has not tagged yet. Other processes and system settings are not touched.
On other systems this does nothing.
"""

from __future__ import annotations

import sys
import threading
from collections.abc import Iterator, Mapping
from contextlib import contextmanager

POLL_S = 0.1  # a new process runs untagged for at most this long


def below(root: int, parents: Mapping[int, int]) -> set[int]:
    """The processes started by ``root``, by those, and so on (``parents``: pid -> parent)."""
    found: set[int] = set()
    grew = True
    while grew:
        grew = False
        for pid, parent in parents.items():
            if pid not in found and pid != root and (parent == root or parent in found):
                found.add(pid)
                grew = True
    return found


class SystemHost:
    def __init__(self, poll_s: float = POLL_S) -> None:
        self._poll_s = poll_s

    @contextmanager
    def unthrottled(self) -> Iterator[None]:
        """While entered, the processes below this one are tagged as they appear."""
        if sys.platform != "win32":
            yield
            return
        stop = threading.Event()
        watcher = threading.Thread(target=self._watch, args=(stop,), daemon=True)
        watcher.start()
        try:
            yield
        finally:
            stop.set()
            watcher.join()

    def _watch(self, stop: threading.Event) -> None:
        if sys.platform != "win32":
            return
        from adapters.host_system.windows import own_pid, parents, tag_high_qos

        me = own_pid()
        tagged: set[int] = set()
        while True:
            table = parents()
            tagged &= table.keys()  # a pid may be given to a new process later
            for pid in below(me, table) - tagged:
                if tag_high_qos(pid):
                    tagged.add(pid)
            if stop.wait(self._poll_s):  # waits for the end of the run, not for time to pass
                return
