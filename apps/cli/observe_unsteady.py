"""``nightplay observe-unsteady``: a game's list of keys that ever wavered in a base (PM np-pm-3
11/30, verification-plan.md 2765, Q11; ADR-0115).

par6 showed one version's base wavering in one set of 3 runs and not in another. So the keys a
base's runs do not show alike are added to the game's list (one key a line, kept once, sorted),
and ``observe-judge --unsteady-list`` leaves every listed key out with its name, as the base's
own wavering ones. Counts only are said.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path

from apps.cli.observe import read_run
from core.i18n import Msg, t
from core.observe.compare import wobbling


def read_list(path: Path | None) -> set[str]:
    if path is None or not path.is_file():
        return set()
    return {line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()}


def add_wavering(listed: Path, base: Sequence[Path]) -> tuple[set[str], set[str], set[str]]:
    """The keys the base's runs wavered on, added to the list: (wavering, added, the whole list)."""
    known = read_list(listed)
    found = wobbling([read_run(path) for path in base])
    listed.parent.mkdir(parents=True, exist_ok=True)
    listed.write_text("".join(f"{key}\n" for key in sorted(known | found)), encoding="utf-8")
    return found, found - known, known | found


def execute_unsteady(listed: Path, base: Sequence[Path], *, echo: Callable[[str], None]) -> int:
    found, added, total = add_wavering(listed, base)
    echo(t(Msg.OBSERVE_UNSTEADY_DONE, runs=len(base), wavering=len(found), added=len(added),
           total=len(total)))  # fmt: skip
    return 0
