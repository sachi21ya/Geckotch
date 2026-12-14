"""``nightplay watch-front``: what the person's screen shows while NightPlay runs a game
(ADR-0087).

Once a second it writes a TSV row: the time, the program whose window is in front, whether
that is Godot, and where the cursor is. It stops after ``--seconds`` or once ``--stop``
exists, and says how often Godot was in front and how often the cursor moved. It is run
beside a replay on a hidden desktop: neither should ever happen at night.
"""

from __future__ import annotations

from collections.abc import Callable
from itertools import pairwise
from pathlib import Path
from typing import Annotated

import typer

from apps.cli.run import ExitCode
from core.i18n import Msg, t
from core.ports import ClockPort
from core.ports_host import ScreenWatchPort

HEADER = "time\tfront\tgodot\tx\ty"
POLL_S = 1.0  # a sample a second (a poll, not a wait for a condition)


def is_godot(program: str) -> bool:
    return program.lower().startswith(("godot", "gdw"))


def execute_watch_front(
    out: Path,
    *,
    seconds: int,
    stop: Path | None,
    screen: ScreenWatchPort,
    clock: ClockPort,
    echo: Callable[[str], None],
) -> int:
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8", newline="\n") as file:
        file.write(HEADER + "\n")
        for second in range(seconds):
            if stop is not None and stop.exists():
                break
            front = screen.front()
            x, y = screen.cursor()
            when = clock.now().astimezone().isoformat(timespec="seconds")
            file.write(f"{when}\t{front}\t{int(is_godot(front))}\t{x}\t{y}\n")
            file.flush()  # the row is there even if the watcher is killed
            if second < seconds - 1:
                clock.sleep(POLL_S)
    rows, godot, moved = summary(out)
    echo(t(Msg.WATCH_FRONT_DONE, rows=rows, godot=godot, moved=moved, path=str(out)))
    return ExitCode.OK


def summary(path: Path) -> tuple[int, int, int]:
    """Rows, rows with Godot in front, and times the cursor moved between two rows."""
    rows = [line.split("\t") for line in path.read_text(encoding="utf-8").splitlines()[1:]]
    godot = sum(row[2] == "1" for row in rows)
    moved = sum(a[3:5] != b[3:5] for a, b in pairwise(rows))
    return len(rows), godot, moved


def watch_front_command(
    out: Annotated[Path, typer.Option("--out", help=t(Msg.WATCH_FRONT_OPT_OUT))],
    seconds: Annotated[
        int, typer.Option("--seconds", min=1, help=t(Msg.WATCH_FRONT_OPT_SECONDS))
    ] = 3600,
    stop: Annotated[Path | None, typer.Option("--stop", help=t(Msg.WATCH_FRONT_OPT_STOP))] = None,
) -> None:
    """``nightplay watch-front`` (registered in main.py)."""
    from adapters.clock_system import SystemClock
    from adapters.host_system.front import SystemFront

    code = execute_watch_front(out.resolve(), seconds=seconds, stop=stop, screen=SystemFront(),
                               clock=SystemClock(), echo=typer.echo)  # fmt: skip
    raise typer.Exit(code)
