"""The ``nightplay diff`` command (D, a preview; ADR-0142), registered in main.py: the real git,
Godot or Unity (ADR-0161 addendum 1) and writer behind apps/cli/diff.py's ports.

The writer is the one D was measured with (writer_s1d.py): claude -p with opus, the note v6's
writers were given (templates/writer-note.txt), no Bash, Glob and Grep refused on the deny
paths, a budget of 3 USD, the person's repository refused to it, and no ANTHROPIC_API_KEY."""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Annotated

import typer

from apps.cli.diff import WRITER_MINUTES, DiffOptions, execute_diff
from apps.cli.diff_stages import Stage
from apps.cli.fail_note import STOPPED, facts_note, said_error, stage_of, warned_of
from apps.cli.write_cli import WRITER_MODEL, WRITER_NOTE
from core.i18n import Msg, t
from core.ports import DoctorPort
from core.ports_loop import AgentPort, VersionPort

WRITER_BUDGET_USD = 3.0  # writer_s1c.py's --max-budget-usd
# h2-write.py: env -u ANTHROPIC_API_KEY, so claude -p bills the person's Claude login, never an
# API key that happens to be set; nor another account, gateway or cloud (review rc19d G)
DROPPED_ENV = (
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_AUTH_TOKEN",
    "ANTHROPIC_BASE_URL",
    "CLAUDE_CODE_USE_BEDROCK",
    "CLAUDE_CODE_USE_VERTEX",
    "CLAUDE_CODE_USE_FOUNDRY",
)


def diff_command(
    before: Annotated[str, typer.Argument(help=t(Msg.DIFF_OPT_BEFORE))] = "HEAD~1",
    after: Annotated[str, typer.Argument(help=t(Msg.DIFF_OPT_AFTER))] = "HEAD",
    project: Annotated[Path, typer.Option("--project", help=t(Msg.VERIFY_OPT_PROJECT))] = Path(),
    minutes: Annotated[
        float, typer.Option("--minutes", min=1, max=WRITER_MINUTES, help=t(Msg.DIFF_OPT_MINUTES))
    ] = WRITER_MINUTES,
    model: Annotated[str, typer.Option("--model", help=t(Msg.WRITE_OPT_MODEL))] = WRITER_MODEL,
    twice: Annotated[bool, typer.Option("--twice", help=t(Msg.DIFF_OPT_TWICE))] = False,
    retry_gate: Annotated[
        bool | None,
        typer.Option(
            "--retry-on-gate-fail/--no-retry-on-gate-fail", help=t(Msg.DIFF_OPT_RETRY_GATE)
        ),
    ] = None,
    drop_editor: Annotated[
        bool,
        typer.Option("--drop-editor/--no-drop-editor", help=t(Msg.DIFF_OPT_DROP_EDITOR)),
    ] = True,
    add_test_framework: Annotated[
        bool,
        typer.Option(
            "--add-test-framework/--no-add-test-framework", help=t(Msg.DIFF_OPT_ADD_TEST_FRAMEWORK)
        ),
    ] = True,
    step: Annotated[Stage, typer.Option("--stage", help=t(Msg.DIFF_OPT_STAGE))] = Stage.ALL,
    place: Annotated[Path | None, typer.Option("--place", help=t(Msg.DIFF_OPT_PLACE))] = None,
) -> None:
    options = DiffOptions(
        project, before, after, minutes=minutes, twice=twice, retry_gate=retry_gate,
        drop_editor=drop_editor, add_test_framework=add_test_framework, stage=step.value,
        place=place,
    )  # fmt: skip
    said: list[str] = []

    def echo(line: str) -> None:
        said.append(line)
        typer.echo(line)

    try:
        code = run_diff(options, echo=echo, model=model)
        stage, error = said_error(said, code)
    except KeyboardInterrupt:  # the copies are gone already (diff.py's finally)
        code, stage, error = STOPPED, stage_of(said, None), t(Msg.FAIL_NOTE_STOPPED)
    if code != 0:  # the note to paste (ADR-0148); where the report is, said above
        for line in facts_note(project.resolve(), code=code, stage=stage, error=error,
                               port=_probe(), warned=warned_of(said)):  # fmt: skip
            typer.echo(line)
    raise typer.Exit(code)


def _probe() -> DoctorPort:
    from adapters.host_system.doctor import SystemDoctor

    return SystemDoctor()


def versions_for(godot: Path, environ: Mapping[str, str]) -> VersionPort:
    """Godot with this process's environment, as every Godot of NightPlay (write_cli.py), less
    the names the writer is refused: it runs the game's code and the tests the AI wrote, and a
    test may print what it reads (ADR-0142 addendum)."""
    from adapters.tests_ai import GodotVersions

    return GodotVersions(godot, {k: v for k, v in environ.items() if k not in DROPPED_ENV})


def unity_versions_for(unity: Path, platform: str, environ: Mapping[str, str]) -> VersionPort:
    """Unity with this process's environment less the writer's refused names, as Godot's
    (ADR-0161 addendum 1)."""
    from adapters.tests_ai import UnityVersions

    kept = {k: v for k, v in environ.items() if k not in DROPPED_ENV}
    return UnityVersions(unity, kept, platform=platform)


def run_diff(
    options: DiffOptions, *, echo: Callable[[str], None], model: str = WRITER_MODEL
) -> int:
    """``nightplay diff`` with the real git, Godot and writer: the command's body, and the body
    of the MCP tool diff_start's background run (apps/cli/check_run.py, ADR-0146)."""
    from adapters.clock_system import SystemClock
    from adapters.host_system.procs import SystemSweeper
    from adapters.llm_claude_cli.writer import ClaudeCliWriter
    from adapters.vcs_git.diff_text import GitDiffText

    note = WRITER_NOTE.read_text(encoding="utf-8").strip()

    def agent_for(place: Path, repository: Path) -> AgentPort:
        return ClaudeCliWriter(place / "bin" / "godot", [place / "tmp", place / "material"],
                               model=model, note=note, bash=False, budget_usd=WRITER_BUDGET_USD,
                               deny=[repository], drop_env=DROPPED_ENV)  # fmt: skip

    return execute_diff(
        options,
        echo=echo,
        environ=os.environ,
        versions_for=lambda godot: versions_for(godot, os.environ),
        unity_versions_for=lambda unity, platform: unity_versions_for(unity, platform, os.environ),
        changes=GitDiffText(),
        agent_for=agent_for,
        sweeper=SystemSweeper(),
        clock=SystemClock(),
    )
