"""Observe a Godot game for twin runs (ADR-0022).

The observer comes in the way the game's own glue does: the probe loads a glue folder
named on the command line (ADR-0014). For an observed run that folder is NightPlay's
(godot_addon/twin/glue), which loads the game's real glue first and then starts the
observer. Nothing is copied into the game and no file of it is changed.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from adapters.device_godot.game import GodotConfig
from core.twin.hits import parse_hits

TWIN_SOURCE = Path(__file__).resolve().parents[2] / "godot_addon" / "twin"
TWIN_GLUE = TWIN_SOURCE / "glue"
GUT_HOOK = TWIN_SOURCE / "gut_hook.gd"
TRACE_FILE = "twin.jsonl"
DEFAULT_EVERY = 15  # frames between two samples


STDOUT_FILE = "godot_stdout.log"  # where GodotProcess puts the game's standard output


def read_hits(log_dir: Path) -> frozenset[str] | None:
    """The marks this run passed (ADR-0056); None when the probe printed none."""
    path = log_dir / STDOUT_FILE
    if not path.is_file():
        return None
    return parse_hits(path.read_text(encoding="utf-8", errors="replace"))


def trace_file(log_dir: Path) -> Path:
    """Where the observer of the run with this evidence folder writes."""
    return log_dir / TRACE_FILE


def observed(config: GodotConfig, *, every: int = DEFAULT_EVERY) -> GodotConfig:
    """The same game, started with the observer: its trace goes to the run's folder."""
    return replace(
        config,
        glue=TWIN_GLUE,
        extra_args=(
            *config.extra_args,
            f"--np-twin-glue={config.glue.as_posix()}",
            f"--np-twin-trace={trace_file(config.log_dir).as_posix()}",
            f"--np-twin-every={every}",
        ),
    )
