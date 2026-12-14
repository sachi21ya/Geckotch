"""A game copy never opened in Godot is imported once before it is played (ADR-0086 addendum).

Without the import the game's own classes are not declared: the glue's states.gd does not
parse and its commands are not there (checkpoint.jump, atobarai-entry 11/26), and the main
scene's scripts do not load (11/27: the scene had 1 node in a never-opened copy and 17 in
an imported one, so a recording never followed itself across them). ``geckotch enter``,
``record`` and ``replay`` all import first; the import is kept for the next runs.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from adapters.device_godot import import_resources
from apps.cli.godot_project import RUNS_FOLDER, GodotProject
from apps.cli.run import new_run_folder
from core.i18n import Msg, t
from core.ports import ClockPort, RunEnvironmentError

CLASS_CACHE = Path(".godot") / "global_script_class_cache.cfg"  # there once imported
IMPORT_LOG = "import.log"

Importer = Callable[[Path, Path, Path], object]  # (Godot, the game's folder, the log)


def default_importer(executable: Path, game: Path, log: Path) -> None:
    import_resources(executable, game, log, user_dir=log.parent / "appdata")


def import_if_new(
    project: GodotProject,
    executable: Path,
    *,
    clock: ClockPort,
    echo: Callable[[str], None],
    importer: Importer | None = None,
) -> bool:
    """False when the import failed (said)."""
    if (project.game / CLASS_CACHE).is_file():
        return True
    log = new_run_folder(project.glue / RUNS_FOLDER / "geckotch", clock) / IMPORT_LOG
    echo(t(Msg.GECKOTCH_ENTER_IMPORT, path=str(project.game), log=str(log)))
    try:
        (importer or default_importer)(executable, project.game, log)
    except RunEnvironmentError as error:
        echo(t(Msg.GECKOTCH_FAILED, detail=str(error)))
        return False
    return True
