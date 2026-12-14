"""The ``nightplay diff`` command (D, a preview; ADR-0142), registered in main.py: the real git,
Godot and writer behind apps/cli/diff.py's ports.

The writer is the one D was measured with (writer_s1d.py): claude -p with opus, the note v6's
writers were given (templates/writer-note.txt), no Bash, Glob and Grep refused on the deny
paths, a budget of 3 USD, the person's repository refused to it, and no ANTHROPIC_API_KEY."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Annotated

import typer

from apps.cli.diff import WRITER_MINUTES, DiffOptions, execute_diff
from apps.cli.write_cli import WRITER_MODEL, WRITER_NOTE
from core.i18n import Msg, t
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
) -> None:
    from adapters.clock_system import SystemClock
    from adapters.host_system.procs import SystemSweeper
    from adapters.llm_claude_cli.writer import ClaudeCliWriter
    from adapters.tests_ai import GodotVersions
    from adapters.vcs_git.diff_text import GitDiffText

    note = WRITER_NOTE.read_text(encoding="utf-8").strip()

    def agent_for(place: Path, repository: Path) -> AgentPort:
        return ClaudeCliWriter(place / "bin" / "godot", [place / "tmp", place / "material"],
                               model=model, note=note, bash=False, budget_usd=WRITER_BUDGET_USD,
                               deny=[repository], drop_env=DROPPED_ENV)  # fmt: skip

    def versions_for(godot: Path) -> VersionPort:
        # this process's environment, as every Godot of NightPlay (write_cli.py)
        return GodotVersions(godot, os.environ)

    code = execute_diff(
        DiffOptions(project, before, after, minutes=minutes),
        echo=typer.echo,
        environ=os.environ,
        versions_for=versions_for,
        changes=GitDiffText(),
        agent_for=agent_for,
        sweeper=SystemSweeper(),
        clock=SystemClock(),
    )
    raise typer.Exit(code)
