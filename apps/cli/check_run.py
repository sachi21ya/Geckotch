"""The body of a check started by the Geckotch MCP (ADR-0065, ADR-0066, ADR-0146).

``python -m apps.cli.check_run <state.json>``: runs the quick twin (or, for an observe
state, the agent's AI tests) for the state's two versions, its output going to the log
the starter opened, and writes the end (exit code, the result table) back into the
state file, whatever happens on the way.
"""

from __future__ import annotations

import os
import sys
import traceback
from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path

from adapters.host_system import SystemHost
from apps.cli.godot_project import find_game
from apps.cli.make_tests import MakeTestsOptions
from apps.cli.observe_quick import ObserveQuickOptions, execute_observe_quick
from apps.cli.page_lock import held
from apps.cli.run import ExitCode
from apps.cli.twin_quick import CONFIG, GLUE, QuickOptions, execute_quick
from apps.ui.results import Failed, stamp_of, write_failed
from core.check.state import read_state
from core.i18n import Msg, t
from core.ports import MeasureLockPort
from core.schema import DefinitionError, load_project_config
from core.schema.documents import CheckSettings

RESULTS = "twin"  # beside the check's folder (ui_cli.RESULTS)


def run_check(
    state_file: Path,
    *,
    quick: Callable[..., int] = execute_quick,
    observe: Callable[..., int] = execute_observe_quick,
    make: Callable[..., int] | None = None,
    diff: Callable[..., int] | None = None,
    echo: Callable[[str], None] = print,
    now: Callable[[], str] = lambda: datetime.now().isoformat(timespec="seconds"),
    replay: Callable[[Path, Path, Callable[[str], None]], Path | None] | None = None,
    lock: MeasureLockPort | None = None,
) -> int:
    """``replay``: the second check after the twin's table (PM 11/27); ``main`` gives it."""
    state = read_state(state_file.read_text(encoding="utf-8"))
    saved = t(Msg.EVAL_SAVED, path="")
    table: list[str] = []

    lines: list[str] = []

    def say(line: str) -> None:
        lines.append(line)
        if line.startswith(saved):
            table.append(line[len(saved) :])
        echo(line)

    project = Path(state.project)
    report: Path | None = None
    owner = f"geckotch check from the page ({project.name})"
    with held(state_file, owner, lock):  # this PC's measuring lock, when it has one (rc7)
        try:
            with SystemHost().unthrottled():
                if state.kind == "diff":  # D, as `nightplay diff` runs it (ADR-0146)
                    code = int((diff or _diff)(project, state.base, state.head, twice=state.twice,
                                               retry_gate=state.retry_gate,
                                               drop_editor=state.drop_editor,
                                               add_test_framework=state.add_test_framework,
                                               echo=say))  # fmt: skip
                elif state.kind == "make":  # v6's writer and gate (ADR-0121)
                    given_make = MakeTestsOptions(project, state.head)
                    code = int((make or _make)(given_make, echo=say, environ=os.environ))
                elif state.kind == "observe":
                    given = ObserveQuickOptions(
                        project, state.base, state.head, triage=state.triage
                    )
                    code = int(observe(given, echo=say, environ=os.environ))
                else:
                    options = QuickOptions(project, state.base, state.head, geckotch=True,
                                           reruns=page_reruns(project))  # fmt: skip
                    code = int(quick(options, echo=say, environ=os.environ))
        except Exception:  # the end must be written whatever broke
            say(traceback.format_exc())
            code = int(ExitCode.ENVIRONMENT)
        if replay is not None and state.kind == "twin" and table:
            try:
                report = replay(project, Path(table[-1]), say)
            except Exception:  # the twin's end is still written; the log says what broke
                say(traceback.format_exc())
    if state.kind == "twin" and not table and code != ExitCode.OK:
        said = [line for line in lines if line.strip()]
        write_failed(state_file.parent.parent / RESULTS, Failed(
            stamp=stamp_of(state.started_at), at=state.started_at[:16].replace("T", " "),
            base=state.base, head=state.head, code=code,
            reason=said[-1].splitlines()[-1] if said else "", log=state.log))  # fmt: skip
    # The starter wrote the pid after this process began: read the file again.
    latest = read_state(state_file.read_text(encoding="utf-8"))
    done = latest.finished(exit_code=code, ended_at=now(), table=table[-1] if table else None,
                           replay=str(report) if report is not None else None)  # fmt: skip
    state_file.write_text(done.to_text(), encoding="utf-8")
    return code


def _make(
    options: MakeTestsOptions, *, echo: Callable[[str], None], environ: Mapping[str, str]
) -> int:
    from apps.cli.make_tests import execute_make_tests
    from apps.cli.write_cli import WRITER_MODEL, run_gate, run_writer

    return execute_make_tests(
        options,
        echo=echo,
        environ=environ,
        write=lambda written: run_writer(written, WRITER_MODEL, echo),
        gate=lambda place, godot: run_gate(place, godot, echo),
    )


def _diff(
    project: Path,
    before: str,
    after: str,
    *,
    twice: bool,
    retry_gate: bool | None,
    drop_editor: bool = True,
    add_test_framework: bool = True,
    echo: Callable[[str], None],
) -> int:
    from apps.cli.diff import DiffOptions
    from apps.cli.diff_cli import run_diff

    options = DiffOptions(project, before, after, twice=twice, retry_gate=retry_gate,
                          drop_editor=drop_editor,
                          add_test_framework=add_test_framework)  # fmt: skip
    return run_diff(options, echo=echo)


def page_reruns(project: Path) -> int:
    """The game's check.reruns (ADR-0119): 2 unless its nightplay.yaml says otherwise, or
    cannot be read (the twin then says what is wrong with it, as before)."""
    config = (find_game(project) or project) / GLUE / CONFIG
    try:
        return load_project_config(config.read_text(encoding="utf-8"), str(config)).check.reruns
    except (OSError, DefinitionError):
        return CheckSettings().reruns


def main() -> None:
    from apps.language import use_language

    use_language(os.environ)
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    from adapters.host_system.measure_lock import lock_from_env

    sys.exit(run_check(Path(sys.argv[1]), replay=_replay, lock=lock_from_env(os.environ)))


def _replay(project: Path, table: Path, echo: Callable[[str], None]) -> Path | None:
    """The replay check on a hidden desktop of its own (ADR-0087)."""
    from adapters.host_system.desktop import HiddenDesktop
    from apps.cli.replay_check import after_twin

    with HiddenDesktop() as desktop:
        return after_twin(project, table, environ=os.environ, echo=echo, desktop=desktop)


if __name__ == "__main__":
    main()
