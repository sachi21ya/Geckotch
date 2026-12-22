"""Command line entry point: ``nightplay run``, ``verify``, ``eval``, ``godot`` and the rest."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Annotated

import typer

from adapters.host_system import SystemHost
from apps.cli.bisect_cli import bisect_app
from apps.cli.check import CheckOptions, execute_check
from apps.cli.checkpoint import CheckpointOptions, JumpOptions, execute_checkpoint, execute_jump
from apps.cli.classify import ClassifyOptions, execute_answer, execute_classify
from apps.cli.diff_cli import diff_command
from apps.cli.evaluation import DEFAULT_SET, EvalOptions, execute_eval
from apps.cli.explore import ExploreOptions, execute_explore, execute_replay
from apps.cli.geckotch_cli import geckotch_app
from apps.cli.godot import execute_check_export, execute_install
from apps.cli.init import execute_init
from apps.cli.observe import ObserveOptions, execute_observe
from apps.cli.run import RunOptions, execute_run
from apps.cli.selftest import DEFAULT_PROJECT, SelftestOptions, execute_selftest
from apps.cli.setup import setup_command
from apps.cli.twin import TwinOptions, execute_twin
from apps.cli.twin_quick import DEFAULT_RUNS, QuickOptions, execute_quick
from apps.cli.ui_cli import ui_command
from apps.cli.verify import VerifyOptions, execute_verify
from apps.cli.watch_front import watch_front_command
from apps.cli.write_cli import make_tests_command, write_command, write_gate_command
from core.i18n import Msg, t

# Only what a user runs is listed; the rest stays callable, hidden (ADR-0161 addendum 34).
# Plain help, not Rich: Rich wraps at spaces only and cuts Japanese lines with "…".
app = typer.Typer(
    help=t(Msg.CLI_HELP), add_completion=False, no_args_is_help=True, rich_markup_mode=None
)
godot_app = typer.Typer(help=t(Msg.GODOT_HELP), no_args_is_help=True, rich_markup_mode=None)
app.add_typer(godot_app, name="godot", hidden=True)
app.add_typer(geckotch_app, name="geckotch", hidden=True)
app.add_typer(bisect_app, name="bisect", hidden=True)
app.command("watch-front", hidden=True, help=t(Msg.WATCH_FRONT_HELP))(watch_front_command)
app.command("write", hidden=True, help=t(Msg.WRITE_HELP))(write_command)
app.command("write-gate", hidden=True, help=t(Msg.WRITE_GATE_HELP))(write_gate_command)
app.command("make-tests", hidden=True, help=t(Msg.MAKE_TESTS_HELP))(make_tests_command)
app.command("diff", help=t(Msg.DIFF_HELP))(diff_command)


@app.callback()
def _root() -> None:
    """Keep the commands as subcommands."""


@app.command("doctor", help=t(Msg.DOCTOR_HELP))
def doctor(
    project: Annotated[Path, typer.Option("--project", help=t(Msg.VERIFY_OPT_PROJECT))] = Path(),
) -> None:
    from adapters.host_system.doctor import SystemDoctor
    from apps.cli.doctor import execute_doctor

    raise typer.Exit(execute_doctor(project.resolve(), port=SystemDoctor(), echo=typer.echo))


@app.command("run", hidden=True, help=t(Msg.CLI_RUN_HELP))
def run(
    web: Annotated[str, typer.Option("--web", help=t(Msg.CLI_OPT_WEB))],
    project: Annotated[Path, typer.Argument(help=t(Msg.CLI_ARG_PROJECT))] = Path(),
    test: Annotated[list[str] | None, typer.Option("--test", help=t(Msg.CLI_OPT_TEST))] = None,
    tag: Annotated[list[str] | None, typer.Option("--tag", help=t(Msg.CLI_OPT_TAG))] = None,
    param: Annotated[list[str] | None, typer.Option("--param", help=t(Msg.CLI_OPT_PARAM))] = None,
    out: Annotated[Path | None, typer.Option("--out", help=t(Msg.CLI_OPT_OUT))] = None,
    headed: Annotated[bool, typer.Option("--headed", help=t(Msg.CLI_OPT_HEADED))] = False,
) -> None:
    options = RunOptions(
        project=project,
        web=web,
        tests=tuple(test or ()),
        tags=tuple(tag or ()),
        params=tuple(param or ()),
        out=out,
        headed=headed,
    )
    raise typer.Exit(execute_run(options, echo=typer.echo))


@app.command("selftest", hidden=True, help=t(Msg.SELFTEST_HELP))
def selftest(
    project: Annotated[
        Path, typer.Option("--project", help=t(Msg.SELFTEST_OPT_PROJECT))
    ] = DEFAULT_PROJECT,
    web: Annotated[str | None, typer.Option("--web", help=t(Msg.SELFTEST_OPT_WEB))] = None,
    repeat: Annotated[int, typer.Option("--repeat", min=1, help=t(Msg.SELFTEST_OPT_REPEAT))] = 20,
    out: Annotated[Path | None, typer.Option("--out", help=t(Msg.CLI_OPT_OUT))] = None,
    headed: Annotated[bool, typer.Option("--headed", help=t(Msg.CLI_OPT_HEADED))] = False,
) -> None:
    options = SelftestOptions(project=project, web=web, repeat=repeat, out=out, headed=headed)
    raise typer.Exit(execute_selftest(options, echo=typer.echo))


@app.command("observe-judge", hidden=True, help=t(Msg.OBSERVE_HELP))
def observe_judge(
    base: Annotated[list[Path], typer.Option("--base", help=t(Msg.OBSERVE_OPT_BASE))],
    branch: Annotated[list[Path], typer.Option("--branch", help=t(Msg.OBSERVE_OPT_BRANCH))],
    repo: Annotated[Path | None, typer.Option("--repo", help=t(Msg.OBSERVE_OPT_REPO))] = None,
    base_ref: Annotated[str, typer.Option("--base-ref", help=t(Msg.OBSERVE_OPT_REFS))] = "",
    branch_ref: Annotated[str, typer.Option("--branch-ref", help=t(Msg.OBSERVE_OPT_REFS))] = "",
    tests_only: Annotated[
        bool, typer.Option("--tests-only", help=t(Msg.OBSERVE_OPT_TESTS_ONLY))
    ] = False,
    triage_dir: Annotated[
        Path | None, typer.Option("--triage-dir", help=t(Msg.OBSERVE_OPT_TRIAGE_DIR))
    ] = None,
    triage_template: Annotated[
        Path | None, typer.Option("--triage-template", help=t(Msg.OBSERVE_OPT_TRIAGE_TEMPLATE))
    ] = None,
    tests_dir: Annotated[
        Path | None, typer.Option("--tests-dir", help=t(Msg.OBSERVE_OPT_TESTS_DIR))
    ] = None,
    unsteady_list: Annotated[
        Path | None, typer.Option("--unsteady-list", help=t(Msg.OBSERVE_OPT_UNSTEADY_LIST))
    ] = None,
) -> None:
    options = ObserveOptions(
        tuple(base),
        tuple(branch),
        repo,
        base_ref,
        branch_ref,
        tests_only,
        triage_dir,
        triage_template,
        tests_dir,
        unsteady_list=unsteady_list,
    )
    raise typer.Exit(execute_observe(options, echo=typer.echo))


@app.command("observe-unsteady", hidden=True, help=t(Msg.OBSERVE_UNSTEADY_HELP))
def observe_unsteady(
    listed: Annotated[Path, typer.Option("--list", help=t(Msg.OBSERVE_UNSTEADY_OPT_LIST))],
    base: Annotated[list[Path], typer.Option("--base", help=t(Msg.OBSERVE_OPT_BASE))],
) -> None:
    from apps.cli.observe_unsteady import execute_unsteady

    raise typer.Exit(execute_unsteady(listed, base, echo=typer.echo))


@app.command("fast-check", hidden=True, help=t(Msg.FAST_CHECK_HELP))
def fast_check(
    project: Annotated[Path, typer.Option("--project", help=t(Msg.VERIFY_OPT_PROJECT))] = Path(),
    ref: Annotated[str, typer.Option("--ref", help=t(Msg.FAST_CHECK_OPT_REF))] = "HEAD",
    runs: Annotated[int, typer.Option("--fast-runs", help=t(Msg.FAST_CHECK_OPT_RUNS))] = 4,
) -> None:
    from adapters.host_system.measure_lock import lock_from_env
    from apps.cli.fast_check import FastCheckOptions, execute_fast_check

    options = FastCheckOptions(project, ref, fast_runs=runs)
    lock = lock_from_env(os.environ)
    raise typer.Exit(execute_fast_check(options, echo=typer.echo, environ=os.environ, lock=lock))


@app.command("verify", hidden=True, help=t(Msg.VERIFY_HELP))
def verify(
    project: Annotated[Path, typer.Option("--project", help=t(Msg.VERIFY_OPT_PROJECT))] = Path(),
    render: Annotated[bool, typer.Option("--render", help=t(Msg.VERIFY_OPT_RENDER))] = False,
    scenario: Annotated[
        list[str] | None, typer.Option("--scenario", help=t(Msg.VERIFY_OPT_SCENARIO))
    ] = None,
    repeat: Annotated[int, typer.Option("--repeat", min=1, help=t(Msg.VERIFY_OPT_REPEAT))] = 1,
    seed: Annotated[int | None, typer.Option("--seed", help=t(Msg.VERIFY_OPT_SEED))] = None,
    out: Annotated[Path | None, typer.Option("--out", help=t(Msg.CLI_OPT_OUT))] = None,
    scenarios_dir: Annotated[
        Path | None, typer.Option("--scenarios-dir", help=t(Msg.VERIFY_OPT_SCENARIOS_DIR))
    ] = None,
) -> None:
    options = VerifyOptions(
        project=project,
        render=render,
        scenarios=tuple(scenario or ()),
        repeat=repeat,
        out=out,
        seed=seed,
        scenario_dir=scenarios_dir,
    )
    raise typer.Exit(execute_verify(options, echo=typer.echo))


@app.command("checkpoint", hidden=True, help=t(Msg.CHECKPOINT_HELP))
def checkpoint(
    name: Annotated[str, typer.Argument(help=t(Msg.CHECKPOINT_OPT_NAME))],
    project: Annotated[Path, typer.Option("--project", help=t(Msg.VERIFY_OPT_PROJECT))] = Path(),
    at: Annotated[str | None, typer.Option("--at", help=t(Msg.CHECKPOINT_OPT_AT))] = None,
    scenario: Annotated[
        str | None, typer.Option("--scenario", help=t(Msg.CHECKPOINT_OPT_SCENARIO))
    ] = None,
    step: Annotated[str | None, typer.Option("--step", help=t(Msg.CHECKPOINT_OPT_STEP))] = None,
    frames: Annotated[int, typer.Option("--frames", min=0, help=t(Msg.CHECKPOINT_OPT_FRAMES))] = 0,
    seed: Annotated[int | None, typer.Option("--seed", help=t(Msg.VERIFY_OPT_SEED))] = None,
) -> None:
    options = CheckpointOptions(project, name, at, scenario, step, frames, seed)
    raise typer.Exit(execute_checkpoint(options, echo=typer.echo))


@app.command("jump", hidden=True, help=t(Msg.JUMP_HELP))
def jump(
    name: Annotated[str, typer.Argument(help=t(Msg.CHECKPOINT_OPT_NAME))],
    project: Annotated[Path, typer.Option("--project", help=t(Msg.VERIFY_OPT_PROJECT))] = Path(),
    check: Annotated[bool, typer.Option("--check", help=t(Msg.JUMP_OPT_CHECK))] = False,
    repeat: Annotated[int, typer.Option("--repeat", min=1, help=t(Msg.JUMP_OPT_REPEAT))] = 1,
    headless: Annotated[bool, typer.Option("--headless", help=t(Msg.JUMP_OPT_HEADLESS))] = False,
) -> None:
    options = JumpOptions(project, name, check=check, repeat=repeat, headless=headless)
    raise typer.Exit(execute_jump(options, echo=typer.echo))


@app.command("explore", hidden=True, help=t(Msg.EXPLORE_HELP))
def explore(
    project: Annotated[Path, typer.Option("--project", help=t(Msg.VERIFY_OPT_PROJECT))] = Path(),
    runs: Annotated[int, typer.Option("--runs", min=1, help=t(Msg.EXPLORE_OPT_RUNS))] = 40,
    seed: Annotated[int | None, typer.Option("--seed", help=t(Msg.EXPLORE_OPT_SEED))] = None,
    parallel: Annotated[
        int | None, typer.Option("--parallel", min=1, help=t(Msg.EXPLORE_OPT_PARALLEL))
    ] = None,
    keep_going: Annotated[
        bool, typer.Option("--keep-going", help=t(Msg.EXPLORE_OPT_KEEP_GOING))
    ] = False,
) -> None:
    options = ExploreOptions(project, runs, seed, parallel, keep_going)
    raise typer.Exit(execute_explore(options, echo=typer.echo))


@app.command("replay", hidden=True, help=t(Msg.REPLAY_HELP))
def replay(
    file: Annotated[Path, typer.Argument(help=t(Msg.REPLAY_OPT_FILE))],
    repeat: Annotated[int, typer.Option("--repeat", min=1, help=t(Msg.REPLAY_OPT_REPEAT))] = 1,
    project: Annotated[
        Path | None, typer.Option("--project", help=t(Msg.VERIFY_OPT_PROJECT))
    ] = None,
) -> None:
    raise typer.Exit(execute_replay(file, repeat=repeat, echo=typer.echo, project_dir=project))


@app.command("classify", hidden=True, help=t(Msg.CLASSIFY_HELP))
def classify_command(
    project: Annotated[Path, typer.Option("--project", help=t(Msg.VERIFY_OPT_PROJECT))] = Path(),
    observation: Annotated[
        str | None, typer.Option("--observation", help=t(Msg.CLASSIFY_OPT_OBSERVATION))
    ] = None,
    repro: Annotated[Path | None, typer.Option("--repro", help=t(Msg.CLASSIFY_OPT_REPRO))] = None,
    cases: Annotated[Path | None, typer.Option("--cases", help=t(Msg.CLASSIFY_OPT_CASES))] = None,
) -> None:
    options = ClassifyOptions(project, observation, repro, cases)
    raise typer.Exit(execute_classify(options, echo=typer.echo))


@app.command("answer", hidden=True, help=t(Msg.ANSWER_HELP))
def answer_command(
    question: Annotated[str, typer.Option("--question", help=t(Msg.ANSWER_OPT_QUESTION))],
    answer: Annotated[str, typer.Option("--answer", help=t(Msg.ANSWER_OPT_ANSWER))],
    project: Annotated[Path, typer.Option("--project", help=t(Msg.VERIFY_OPT_PROJECT))] = Path(),
) -> None:
    raise typer.Exit(execute_answer(project, question, answer, echo=typer.echo))


@app.command("eval", hidden=True, help=t(Msg.EVAL_HELP))
def eval_command(
    set_file: Annotated[Path, typer.Option("--set", help=t(Msg.EVAL_OPT_SET))] = DEFAULT_SET,
    branch: Annotated[
        list[str] | None, typer.Option("--branch", help=t(Msg.EVAL_OPT_BRANCH))
    ] = None,
    runs: Annotated[int | None, typer.Option("--runs", min=1, help=t(Msg.EVAL_OPT_RUNS))] = None,
    parallel: Annotated[
        int | None, typer.Option("--parallel", min=1, help=t(Msg.EVAL_OPT_PARALLEL))
    ] = None,
    jobs: Annotated[int | None, typer.Option("--jobs", min=1, help=t(Msg.EVAL_OPT_JOBS))] = None,
) -> None:
    options = EvalOptions(set_file, tuple(branch or ()), runs, parallel, jobs)
    raise typer.Exit(execute_eval(options, echo=typer.echo))


@app.command("init", help=t(Msg.INIT_HELP))
def init_command(
    project: Annotated[Path, typer.Option("--project", help=t(Msg.INIT_OPT_PROJECT))] = Path(),
    godot: Annotated[Path | None, typer.Option("--godot", help=t(Msg.INIT_OPT_GODOT))] = None,
) -> None:
    raise typer.Exit(execute_init(project, godot=godot, echo=typer.echo, environ=os.environ))


app.command("ui", help=t(Msg.UI_HELP))(ui_command)
app.command("setup", help=t(Msg.SETUP_HELP))(setup_command)


@app.command("twin", hidden=True, help=t(Msg.TWIN_HELP))
def twin_command(
    set_file: Annotated[Path, typer.Option("--set", help=t(Msg.EVAL_OPT_SET))] = DEFAULT_SET,
    branch: Annotated[
        list[str] | None, typer.Option("--branch", help=t(Msg.EVAL_OPT_BRANCH))
    ] = None,
    runs: Annotated[int | None, typer.Option("--runs", min=1, help=t(Msg.EVAL_OPT_RUNS))] = None,
    parallel: Annotated[
        int | None, typer.Option("--parallel", min=1, help=t(Msg.EVAL_OPT_PARALLEL))
    ] = None,
    jobs: Annotated[int | None, typer.Option("--jobs", min=1, help=t(Msg.EVAL_OPT_JOBS))] = None,
    tests: Annotated[bool, typer.Option(help=t(Msg.TWIN_OPT_TESTS))] = True,
    check: Annotated[bool, typer.Option(help=t(Msg.TWIN_OPT_CHECK))] = True,
    explain: Annotated[bool, typer.Option(help=t(Msg.TWIN_OPT_EXPLAIN))] = True,
    confirm: Annotated[bool, typer.Option(help=t(Msg.TWIN_OPT_CONFIRM))] = True,
    reruns: Annotated[int, typer.Option("--reruns", min=0, max=5, help=t(Msg.TWIN_OPT_RERUNS))] = 0,
    base: Annotated[str | None, typer.Option("--base", help=t(Msg.TWIN_OPT_BASE))] = None,
    head: Annotated[str, typer.Option("--head", help=t(Msg.TWIN_OPT_HEAD))] = "HEAD",
    project: Annotated[Path, typer.Option("--project", help=t(Msg.TWIN_OPT_PROJECT))] = Path(),
    work: Annotated[Path | None, typer.Option("--work", help=t(Msg.TWIN_OPT_WORK))] = None,
) -> None:
    if base is not None:
        quick = QuickOptions(
            project,
            base,
            head,
            work,
            runs=runs or DEFAULT_RUNS,
            parallel=parallel,
            tests=tests,
            check=check,
            explain=explain,
            confirm=confirm,
            reruns=reruns,
        )
        with SystemHost().unthrottled():
            code = execute_quick(quick, echo=typer.echo, environ=os.environ)
        raise typer.Exit(code)
    options = TwinOptions(
        set_file,
        tuple(branch or ()),
        runs,
        parallel,
        jobs,
        tests=tests,
        check=check,
        explain=explain,
        confirm=confirm,
        reruns=reruns,
    )
    # Every game a twin run starts is headless: the system would time them by whether
    # the terminal's window is in front (ADR-0039).
    with SystemHost().unthrottled():
        code = execute_twin(options, echo=typer.echo)
    raise typer.Exit(code)


@app.command("check", hidden=True, help=t(Msg.CHECK_HELP))
def check_command(
    record: Annotated[Path, typer.Argument(help=t(Msg.CHECK_OPT_RECORD))],
    remeasured: Annotated[
        Path | None, typer.Option("--remeasured", help=t(Msg.CHECK_OPT_REMEASURED))
    ] = None,
    baseline: Annotated[
        Path | None, typer.Option("--baseline", help=t(Msg.CHECK_OPT_BASELINE))
    ] = None,
    cores: Annotated[str | None, typer.Option("--cores", help=t(Msg.CHECK_OPT_CORES))] = None,
    rows: Annotated[Path | None, typer.Option("--rows", help=t(Msg.CHECK_OPT_ROWS))] = None,
) -> None:
    options = CheckOptions(record, remeasured, baseline, cores, rows)
    raise typer.Exit(execute_check(options, echo=typer.echo))


@godot_app.command("install", help=t(Msg.GODOT_INSTALL_HELP))
def godot_install(
    project: Annotated[Path, typer.Option("--project", help=t(Msg.GODOT_OPT_PROJECT))] = Path(),
) -> None:
    raise typer.Exit(execute_install(project, echo=typer.echo))


@godot_app.command("check-export", help=t(Msg.GODOT_CHECK_HELP))
def godot_check_export(
    project: Annotated[Path, typer.Option("--project", help=t(Msg.GODOT_OPT_PROJECT))] = Path(),
    preset: Annotated[str, typer.Option("--preset", help=t(Msg.GODOT_OPT_PRESET))] = "Windows",
    out: Annotated[Path | None, typer.Option("--out", help=t(Msg.CLI_OPT_OUT))] = None,
) -> None:
    raise typer.Exit(execute_check_export(project, preset=preset, out=out, echo=typer.echo))


def main() -> None:
    # Japanese output must survive pipes and CI logs, not only the console.
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")
    app()
