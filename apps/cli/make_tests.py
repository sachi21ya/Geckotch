"""``nightplay make-tests``: a tester's game gets its AI tests from v6's writer and gate (ADR-0121).

The writer (``nightplay write``: claude -p, opus, 60 minutes, the game's tree at ``ref`` only,
v6's request) writes in a place of NightPlay's own for this repository (``writers/<when>/``),
and the gate (``nightplay write-gate``) checks what it wrote. Only tests the gate passed are kept:
they go where the check reads them, ``nightplay/ai_tests`` beside project.godot (the only folder
NightPlay may add to a game), with the writer's ``res://ai_tests`` said as that place. Tests
there before are set aside beside it (``ai_tests.before-<when>``), never deleted.
"""

from __future__ import annotations

import re
import shutil
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from adapters.vcs_git import PrivateClone
from apps.cli.godot_project import ProjectError, load_godot_project
from apps.cli.made_tests import mark_made
from apps.cli.observe_quick import TESTS
from apps.cli.run import ExitCode
from apps.cli.twin_quick import default_place
from apps.cli.write import OBSERVER, WriteOptions
from apps.cli.write import TESTS as WRITTEN
from apps.cli.write_gate import GATE
from core.i18n import Msg, t
from core.ports import WorkspaceError
from core.schema import DefinitionError

WRITERS = "writers"
REQUEST = Path(__file__).parent / "templates" / "writer-obs.md"  # v6's, as it was
_WRITTEN_PLACE = re.compile(rf"res://{WRITTEN}(?=[/\"'])")


@dataclass(frozen=True)
class MakeTestsOptions:
    project: Path  # the folder with nightplay/nightplay.yaml
    ref: str = "HEAD"
    work: Path | None = None
    minutes: float = 60.0


def execute_make_tests(
    options: MakeTestsOptions,
    *,
    echo: Callable[[str], None],
    environ: Mapping[str, str],
    write: Callable[[WriteOptions], int],
    gate: Callable[[Path, Path], int],  # (the writer's place, Godot)
    now: Callable[[], str] = lambda: f"{datetime.now():%Y%m%d-%H%M%S}",
) -> int:
    try:
        project = load_godot_project(options.project.resolve(), environ)
        top = PrivateClone.toplevel(project.game)
    except (ProjectError, DefinitionError) as error:
        echo(str(error))
        return ExitCode.DEFINITION
    except WorkspaceError:
        echo(t(Msg.TWIN_QUICK_NOT_GIT, path=str(options.project)))
        return ExitCode.DEFINITION
    inside = project.game.resolve().relative_to(top.resolve()).as_posix()
    inside = "" if inside == "." else inside
    when = now()
    place = (options.work or default_place(top, environ)).resolve() / WRITERS / when
    written = WriteOptions(top, options.ref, place, REQUEST, project.executable, inside,
                           options.minutes)  # fmt: skip
    code = write(written)
    if code != ExitCode.OK:
        return code
    if gate(place, project.executable) != ExitCode.OK:
        echo(t(Msg.MAKE_TESTS_GATE_FAILED, path=str(place / GATE)))
        return ExitCode.FAILED
    target = project.game / TESTS
    if target.exists():
        target.rename(target.with_name(f"{target.name}.before-{when}"))
    shutil.copytree(place / "tree" / inside / WRITTEN, target)
    for script in target.rglob("*.gd"):
        text = script.read_text(encoding="utf-8")
        script.write_text(_WRITTEN_PLACE.sub(f"res://{TESTS}", text), encoding="utf-8")
    mark_made(target, at=when)  # these are v6's: the check says so while they stay as they are
    # counted as the writer counts what it wrote: NightPlay's helper np_observe.gd is not a test
    tests = [p for p in target.rglob("*.gd") if p.name != OBSERVER.name]
    echo(t(Msg.MAKE_TESTS_DONE, count=len(tests), path=str(target)))
    return ExitCode.OK
