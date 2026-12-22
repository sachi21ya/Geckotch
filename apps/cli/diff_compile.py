"""A version that this Unity cannot compile. The version before (ADR-0161 addendum 19): the
import before the writer stops at the compiler's errors, so no test can run on it; D answers
"undecided" with the errors summed up, in place of ending with no report. The version after
alone (addendum 20): the change broke the build, so D answers "changed", with the errors and the
tests that passed on the version before."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from apps.cli.diff_drop import DROPPED, dropped_fields
from apps.cli.diff_testfw import ADDED, added
from core.diffcheck.model import CompileModel, DiffReport
from core.unity.log import compile_errors, missing_build_support

if TYPE_CHECKING:
    from apps.cli.diff_judge import Change

IMPORT_LOG = "import.log"  # the writer's import of the version before (apps/cli/write.py)


def base_compile_report(before: str, after: str, change: Change, writer: Path) -> DiffReport | None:
    """The report when the writer's import of the version before said C# errors; None when it
    did not (it failed for another reason, or the game is not a Unity game)."""
    found = said_errors(writer / IMPORT_LOG) if change.engine == "unity" else None
    if found is None:
        return None
    dropped = dropped_fields([writer / DROPPED], change.place / "changed.md", change.inside)
    return DiffReport.model_validate({
        **dropped,
        "test_framework_added": added(writer / ADDED),
        "before": before,
        "after": after,
        "before_commit": change.before,
        "after_commit": change.after,
        "verdict": "undecided",
        "undecided": ["base_compile_error"],
        "base_compile": found,
        "files": [],
        "defined": 0,
        "cost_usd": None,
        "writer_minutes": 0,
        "writer_timed_out": False,
        "judge": None,
        "after_runs": 0,
        "short_runs": [],
        "new_errors": [],
    })  # fmt: skip


def said_errors(log: Path) -> CompileModel | None:
    """The compiler's errors Unity's log said; None when it said none."""
    if not log.is_file():
        return None
    text = log.read_text("utf-8", "replace")
    found = compile_errors(text)
    if not found.lines:
        return None
    modules, files = missing_build_support(text)
    return CompileModel(codes=found.codes, lines=found.lines, first=found.first,
                        log=log.as_posix(), modules=modules, module_files=files)  # fmt: skip


def passed_before(logs: Sequence[Path]) -> int:
    """The tests that passed on the version before: the fewest of its runs' (``PASS`` lines)."""
    texts = [log.read_text("utf-8", "replace") for log in logs if log.is_file()]
    return min((sum(line.startswith("PASS ") for line in text.splitlines()) for text in texts),
               default=0)  # fmt: skip
