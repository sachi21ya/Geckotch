"""The ``nightplay geckotch`` commands (ADR-0064)."""

from __future__ import annotations

from contextlib import AbstractContextManager, nullcontext
from pathlib import Path
from typing import Annotated

import typer

from adapters.host_system import SystemHost
from apps.cli.geckotch import RecordOptions, execute_record, execute_replay
from apps.cli.geckotch_enter import EnterOptions, execute_enter
from core.i18n import Msg, t

geckotch_app = typer.Typer(help=t(Msg.GECKOTCH_HELP), no_args_is_help=True, rich_markup_mode=None)


@geckotch_app.command("record", help=t(Msg.GECKOTCH_RECORD_HELP))
def record(
    start: Annotated[str, typer.Option("--start", help=t(Msg.GECKOTCH_OPT_START))],
    project: Annotated[Path, typer.Option("--project", help=t(Msg.VERIFY_OPT_PROJECT))] = Path(),
    seed: Annotated[int | None, typer.Option("--seed", help=t(Msg.GECKOTCH_OPT_SEED))] = None,
    bot: Annotated[bool, typer.Option("--bot", help=t(Msg.GECKOTCH_OPT_BOT))] = False,
    frames: Annotated[
        int | None, typer.Option("--frames", min=0, help=t(Msg.GECKOTCH_OPT_FRAMES))
    ] = None,
    minutes: Annotated[
        float, typer.Option("--minutes", min=1, help=t(Msg.GECKOTCH_OPT_MINUTES))
    ] = 30.0,
    out: Annotated[Path | None, typer.Option("--out", help=t(Msg.GECKOTCH_OPT_OUT))] = None,
    hidden_desktop: Annotated[
        bool, typer.Option("--hidden-desktop", help=t(Msg.GECKOTCH_OPT_RECORD_HIDDEN))
    ] = False,
) -> None:
    # A drawn game whose window is not in front would be slowed by Windows and fall
    # behind real time (ADR-0039; G1-0 (a) on 2026-11-25 measured 0.92).
    with SystemHost().unthrottled(), _desktop(hidden_desktop and bot) as desktop:
        options = RecordOptions(project, start, seed, bot, frames, minutes, out, desktop)
        code = execute_record(options, echo=typer.echo)
    raise typer.Exit(code)


@geckotch_app.command("replay", help=t(Msg.GECKOTCH_REPLAY_HELP))
def replay(
    tape: Annotated[Path, typer.Argument(help=t(Msg.GECKOTCH_OPT_TAPE))],
    project: Annotated[
        Path | None, typer.Option("--project", help=t(Msg.VERIFY_OPT_PROJECT))
    ] = None,
    repeat: Annotated[int, typer.Option("--repeat", min=1, help=t(Msg.GECKOTCH_OPT_REPEAT))] = 3,
    headless: Annotated[
        bool, typer.Option("--headless", help=t(Msg.GECKOTCH_OPT_HEADLESS))
    ] = False,
    hidden_desktop: Annotated[
        bool, typer.Option("--hidden-desktop/--on-screen", help=t(Msg.OPT_HIDDEN_DESKTOP))
    ] = True,
) -> None:
    # A drawn game goes to a hidden desktop unless told --on-screen (PM 11/26, ADR-0087)
    with SystemHost().unthrottled(), _desktop(hidden_desktop and not headless) as desktop:
        code = execute_replay(
            tape, echo=typer.echo, project_dir=project, repeat=repeat, headless=headless,
            desktop=desktop,
        )  # fmt: skip
    raise typer.Exit(code)


@geckotch_app.command("walk", help=t(Msg.WALK_HELP))
def walk(
    project: Annotated[Path, typer.Option("--project", help=t(Msg.VERIFY_OPT_PROJECT))] = Path(),
    limit: Annotated[float, typer.Option("--limit", min=10, help=t(Msg.WALK_OPT_LIMIT))] = 120.0,
    then: Annotated[list[str] | None, typer.Option("--then", help=t(Msg.WALK_OPT_THEN))] = None,
    hidden_desktop: Annotated[
        bool, typer.Option("--hidden-desktop/--on-screen", help=t(Msg.OPT_HIDDEN_DESKTOP))
    ] = True,
) -> None:
    from apps.cli.geckotch_walk import execute_walk, parse_then

    held = parse_then(then or [])
    if held is None:
        typer.echo(t(Msg.WALK_BAD_THEN, given=", ".join(then or [])))
        raise typer.Exit(2)
    with SystemHost().unthrottled(), _desktop(hidden_desktop) as desktop:
        code = execute_walk(project.resolve(), limit_s=limit, echo=typer.echo, desktop=desktop,
                            then=held)  # fmt: skip
    raise typer.Exit(code)


@geckotch_app.command("progress", help=t(Msg.PROGRESS_HELP))
def progress(
    tape: Annotated[Path, typer.Argument(help=t(Msg.GECKOTCH_OPT_TAPE))],
    base: Annotated[list[Path], typer.Option("--base", help=t(Msg.PROGRESS_OPT_BASE))],
    head: Annotated[list[Path], typer.Option("--head", help=t(Msg.PROGRESS_OPT_HEAD))],
    out: Annotated[Path | None, typer.Option("--out", help=t(Msg.PROGRESS_OPT_OUT))] = None,
) -> None:
    from apps.cli.geckotch_progress import execute_progress

    raise typer.Exit(execute_progress(tape.resolve(), base, head, echo=typer.echo, out=out))


@geckotch_app.command("sweep", help=t(Msg.SWEEP_HELP))
def sweep(
    project: Annotated[Path, typer.Option("--project", help=t(Msg.VERIFY_OPT_PROJECT))] = Path(),
    base: Annotated[str, typer.Option("--base", help=t(Msg.SWEEP_OPT_BASE))] = "HEAD~1",
    head: Annotated[str, typer.Option("--head", help=t(Msg.SWEEP_OPT_HEAD))] = "HEAD",
    frames: Annotated[int, typer.Option("--frames", min=1, help=t(Msg.SWEEP_OPT_FRAMES))] = 30,
    render: Annotated[bool, typer.Option("--render", help=t(Msg.SWEEP_OPT_RENDER))] = False,
    work: Annotated[Path | None, typer.Option("--work", help=t(Msg.TWIN_OPT_WORK))] = None,
) -> None:
    from apps.cli.geckotch_sweep import SweepOptions, execute_sweep

    options = SweepOptions(project.resolve(), base=base, head=head, frames=frames, work=work)
    # drawn: on a hidden desktop (PM 11/26, ADR-0087); not drawn: --headless
    with SystemHost().unthrottled(), _desktop(render) as desktop:
        code = execute_sweep(options, echo=typer.echo, render_game=render, desktop=desktop)
    raise typer.Exit(code)


@geckotch_app.command("derive", help=t(Msg.DERIVE_HELP))
def derive(
    tape: Annotated[Path, typer.Argument(help=t(Msg.GECKOTCH_OPT_TAPE))],
    project: Annotated[
        Path | None, typer.Option("--project", help=t(Msg.VERIFY_OPT_PROJECT))
    ] = None,
    count: Annotated[int, typer.Option("--count", min=0, help=t(Msg.DERIVE_OPT_COUNT))] = 4,
    step: Annotated[int, typer.Option("--step", min=1, help=t(Msg.DERIVE_OPT_STEP))] = 15,
    hidden_desktop: Annotated[
        bool, typer.Option("--hidden-desktop/--on-screen", help=t(Msg.OPT_HIDDEN_DESKTOP))
    ] = True,
) -> None:
    from apps.cli.geckotch_derive import execute_derive

    with SystemHost().unthrottled(), _desktop(hidden_desktop) as desktop:
        code = execute_derive(tape.resolve(), count=count, step=step, echo=typer.echo,
                              project_dir=project, desktop=desktop)  # fmt: skip
    raise typer.Exit(code)


def _desktop(hidden: bool) -> AbstractContextManager[str]:
    """A hidden desktop for as long as the command lasts (ADR-0087), or "" for the person's."""
    if not hidden:
        return nullcontext("")
    from adapters.host_system.desktop import HiddenDesktop

    return HiddenDesktop()


@geckotch_app.command("enter", help=t(Msg.GECKOTCH_ENTER_HELP))
def enter(
    tape: Annotated[Path, typer.Argument(help=t(Msg.GECKOTCH_OPT_TAPE))],
    out: Annotated[Path, typer.Option("--out", help=t(Msg.GECKOTCH_OPT_ENTRY_OUT))],
    frame: Annotated[int, typer.Option("--frame", min=0, help=t(Msg.GECKOTCH_OPT_ENTRY_FRAME))] = 0,
    tests: Annotated[Path, typer.Option("--tests", help=t(Msg.GECKOTCH_OPT_ENTRY_TESTS))] = Path(),
    name: Annotated[str, typer.Option("--name", help=t(Msg.GECKOTCH_OPT_ENTRY_NAME))] = "base",
    project: Annotated[
        Path | None, typer.Option("--project", help=t(Msg.VERIFY_OPT_PROJECT))
    ] = None,
    runs: Annotated[int, typer.Option("--runs", min=1, help=t(Msg.GECKOTCH_OPT_ENTRY_RUNS))] = 3,
    headless: Annotated[
        bool, typer.Option("--headless", help=t(Msg.GECKOTCH_OPT_HEADLESS))
    ] = False,
    snapshot: Annotated[
        bool, typer.Option("--snapshot", help=t(Msg.GECKOTCH_OPT_SNAPSHOT))
    ] = False,
    time_limit: Annotated[
        float, typer.Option("--time-limit", min=1, help=t(Msg.GECKOTCH_OPT_ENTRY_LIMIT))
    ] = 100.0,
    parallel: Annotated[
        int, typer.Option("--parallel", min=1, help=t(Msg.GECKOTCH_OPT_ENTRY_PARALLEL))
    ] = 1,
    godot: Annotated[
        Path | None, typer.Option("--godot", help=t(Msg.GECKOTCH_OPT_ENTRY_GODOT))
    ] = None,
    hidden_desktop: Annotated[
        bool, typer.Option("--hidden-desktop/--on-screen", help=t(Msg.OPT_HIDDEN_DESKTOP))
    ] = True,
    replay_only: Annotated[
        bool, typer.Option("--replay-only", help=t(Msg.GECKOTCH_OPT_REPLAY_ONLY))
    ] = False,
    perturb: Annotated[str, typer.Option("--perturb", help=t(Msg.GECKOTCH_OPT_PERTURB))] = "",
) -> None:
    # A drawn game, as the replay: not slowed by Windows when its window is not in front.
    with SystemHost().unthrottled(), _desktop(hidden_desktop and not headless) as desktop:
        options = EnterOptions(tape.resolve(), frame, tests.resolve(), out.resolve(), name,
                               project.resolve() if project else None, runs, headless, snapshot,
                               time_limit, godot, desktop, parallel,
                               replay_only=replay_only or bool(perturb),
                               perturb=perturb)  # fmt: skip
        code = execute_enter(options, echo=typer.echo)
    raise typer.Exit(code)
