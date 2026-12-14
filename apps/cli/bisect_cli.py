"""The ``nightplay bisect`` commands (ADR-0067)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Annotated

import typer

from adapters.host_system import SystemHost
from apps.cli.bisect import ChainOptions, execute_bisect_chain
from apps.cli.bisect_player import GodotPlayer
from apps.cli.bisect_run import execute_bisect_run
from core.i18n import Msg, t

bisect_app = typer.Typer(help=t(Msg.BISECT_HELP), no_args_is_help=True, rich_markup_mode=None)


@bisect_app.command("chain", help=t(Msg.BISECT_CHAIN_HELP))
def chain(
    bug: Annotated[str, typer.Option("--bug", help=t(Msg.BISECT_OPT_BUG))],
    harmless: Annotated[Path, typer.Option("--harmless", help=t(Msg.BISECT_OPT_HARMLESS))],
    seed: Annotated[int, typer.Option("--seed", help=t(Msg.BISECT_OPT_SEED))],
    base: Annotated[str, typer.Option("--base", help=t(Msg.BISECT_OPT_BASE))] = "HEAD",
    repository: Annotated[Path, typer.Option("--project", help=t(Msg.TWIN_OPT_PROJECT))] = Path(),
    work: Annotated[Path | None, typer.Option("--work", help=t(Msg.TWIN_OPT_WORK))] = None,
) -> None:
    options = ChainOptions(repository.resolve(), bug, harmless.resolve(), base, seed, work)
    raise typer.Exit(execute_bisect_chain(options, echo=typer.echo, environ=os.environ))


@bisect_app.command("run", help=t(Msg.BISECT_RUN_HELP))
def run(
    chain_file: Annotated[Path, typer.Argument(help=t(Msg.BISECT_OPT_CHAIN))],
    runs: Annotated[int, typer.Option("--runs", min=1, help=t(Msg.BISECT_OPT_RUNS))] = 40,
    seed: Annotated[
        int | None, typer.Option("--explore-seed", help=t(Msg.BISECT_OPT_EXPLORE_SEED))
    ] = None,
    repeat: Annotated[int, typer.Option("--repeat", min=1, help=t(Msg.BISECT_OPT_REPEAT))] = 1,
) -> None:
    clone = Path(json.loads(chain_file.read_text(encoding="utf-8"))["clone"])
    player = GodotPlayer(
        clone, runs=runs, seed=seed, repeat=repeat, echo=typer.echo, environ=os.environ
    )
    with SystemHost().unthrottled():
        code = execute_bisect_run(chain_file, player=player, echo=typer.echo)
    raise typer.Exit(code)
