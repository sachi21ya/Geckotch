"""The ``nightplay write``, ``nightplay write-gate`` and ``nightplay make-tests`` commands
(ADR-0088, ADR-0121), registered in main.py.

The writer is given what v6's writers were given: the request apps/cli/templates/writer-obs.md
(notes r6/w4/prompt-obs.tmpl.md, byte for byte) unless ``--request`` names another, and the note
apps/cli/templates/writer-note.txt on top of its system prompt. ``make-tests`` runs both on the
tester's game and keeps the tests the gate passed (apps/cli/make_tests.py)."""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path
from typing import Annotated

import typer

from apps.cli.make_tests import MakeTestsOptions, execute_make_tests
from apps.cli.write import WriteOptions, execute_write
from apps.cli.write_gate import execute_write_gate
from core.i18n import Msg, t

TEMPLATES = Path(__file__).parent / "templates"
WRITER_REQUEST = TEMPLATES / "writer-obs.md"  # v6's request (sha1 ed4e1864)
WRITER_NOTE = TEMPLATES / "writer-note.txt"  # what v6's writer was told on top of its prompt
WRITER_MODEL = "opus"  # v6's


def run_writer(options: WriteOptions, model: str, echo: Callable[[str], None]) -> int:
    from adapters.clock_system import SystemClock
    from adapters.host_system.procs import SystemSweeper
    from adapters.llm_claude_cli.writer import ClaudeCliWriter
    from adapters.tests_ai import GodotVersions

    place = options.out
    note = WRITER_NOTE.read_text(encoding="utf-8").strip()
    agent = ClaudeCliWriter(place / "bin" / "godot", [place / "tmp", place / "material"],
                            model=model, note=note)  # fmt: skip
    # this process's environment, as every Godot of NightPlay: with none, Windows gives no sockets
    # (WinError 10106) and an editor plugin that opens one loops over every port (W2 G3 11/30)
    return execute_write(options, versions=GodotVersions(options.godot, os.environ), agent=agent,
                         sweeper=SystemSweeper(), clock=SystemClock(), echo=echo)  # fmt: skip


def run_gate(folder: Path, godot: Path, echo: Callable[[str], None]) -> int:
    from adapters.clock_system import SystemClock
    from adapters.tests_ai import GodotVersions

    return execute_write_gate(folder, versions=GodotVersions(godot, os.environ),
                              clock=SystemClock(), echo=echo)  # fmt: skip


def write_command(
    repo: Annotated[Path, typer.Option("--repo", help=t(Msg.WRITE_OPT_REPO))],
    ref: Annotated[str, typer.Option("--ref", help=t(Msg.WRITE_OPT_REF))],
    out: Annotated[Path, typer.Option("--out", help=t(Msg.WRITE_OPT_OUT))],
    godot: Annotated[Path, typer.Option("--godot", help=t(Msg.WRITE_OPT_GODOT))],
    request: Annotated[
        Path, typer.Option("--request", help=t(Msg.WRITE_OPT_REQUEST))
    ] = WRITER_REQUEST,
    project_dir: Annotated[
        str, typer.Option("--project-dir", help=t(Msg.WRITE_OPT_PROJECT_DIR))
    ] = "",
    minutes: Annotated[
        float, typer.Option("--minutes", min=1, help=t(Msg.WRITE_OPT_MINUTES))
    ] = 60.0,
    model: Annotated[str, typer.Option("--model", help=t(Msg.WRITE_OPT_MODEL))] = WRITER_MODEL,
) -> None:
    options = WriteOptions(repo.resolve(), ref, out.resolve(), request.resolve(), godot.resolve(),
                           project_dir, minutes)  # fmt: skip
    raise typer.Exit(run_writer(options, model, typer.echo))


def write_gate_command(
    folder: Annotated[Path, typer.Argument(help=t(Msg.WRITE_OPT_FOLDER))],
    godot: Annotated[Path, typer.Option("--godot", help=t(Msg.WRITE_OPT_GODOT))],
) -> None:
    raise typer.Exit(run_gate(folder.resolve(), godot.resolve(), typer.echo))


def make_tests_command(
    project: Annotated[Path, typer.Option("--project", help=t(Msg.VERIFY_OPT_PROJECT))] = Path(),
    ref: Annotated[str, typer.Option("--ref", help=t(Msg.MAKE_TESTS_OPT_REF))] = "HEAD",
    minutes: Annotated[
        float, typer.Option("--minutes", min=1, help=t(Msg.MAKE_TESTS_OPT_MINUTES))
    ] = 60.0,
) -> None:
    code = execute_make_tests(
        MakeTestsOptions(project, ref, minutes=minutes),
        echo=typer.echo,
        environ=os.environ,
        write=lambda options: run_writer(options, WRITER_MODEL, typer.echo),
        gate=lambda place, godot: run_gate(place, godot, typer.echo),
    )
    raise typer.Exit(code)
