"""Whether both versions hold the game's project.godot, read from git's trees before any
Godot starts (ADR-0148 addendum 1), for ``nightplay diff`` (apps/cli/diff.py)."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from apps.cli.diff_judge import Change
from apps.cli.run import ExitCode
from core.i18n import Msg, t
from core.ports_loop import VersionError, VersionPort

if TYPE_CHECKING:
    from apps.cli.diff_options import DiffOptions


def without_project(
    options: DiffOptions, change: Change, versions: VersionPort, echo: Callable[[str], None]
) -> int | None:
    """The exit code when a version has no project.godot where the game is now, before any
    Godot starts (a commit that moved the game from src/ to the top had its import
    wait 600 seconds), or None when both have it. git's tree only: nothing is copied."""
    top = change.inside == "."  # said in a sentence of its own
    for key, ref, commit in (
        (Msg.DIFF_NO_PROJECT_BEFORE_TOP if top else Msg.DIFF_NO_PROJECT_BEFORE, options.before,
         change.before),
        (Msg.DIFF_NO_PROJECT_AFTER_TOP if top else Msg.DIFF_NO_PROJECT_AFTER, options.after,
         change.after),
    ):  # fmt: skip
        try:
            found = versions.project_dirs(change.top, commit)
        except VersionError as error:
            echo(t(Msg.WRITE_CANNOT_RUN, detail=str(error)))
            return ExitCode.ENVIRONMENT
        if change.inside not in found:
            echo(t(key, ref=ref, place=change.inside))
            return ExitCode.DEFINITION
    return None
