"""``nightplay diff <before> <after>``: D, a preview (ADR-0142).

For one change of the person's game, an AI (claude -p, opus) reads the change and writes tests
on the version before it that print the values the change touches (the request
templates/writer-diff.md: notes r6/w4/prompt-diff4.tmpl.md, sha1 829a1a78, byte for byte). The
gate (``nightplay write-gate``'s) keeps them only when they run on the before version and touch
nothing else. They then run on both versions (apps/cli/diff_runs.py): the before version twice,
the after version once, and a second time only when the first run's judgement found something
(the funnel's plan.py). The runs are judged as observe runs are (``observe_result``): the keys
the before version's runs did not show alike are left out, and nothing is put to triage.

What the measured D was: the writer of writer_s1d.py (no Bash, 3 USD, 15 minutes, the before
version's tree imported first), changed.md as s3cprep.py made it, the gate of h2-gate.sh, and the
judging of h2-judge.sh (the base run twice). As h2-write.py did, the writer may not read the
person's repository (its tree is a copy outside it) and runs without ANTHROPIC_API_KEY.
Beside the judgement the report says which runs reported fewer tests than were written (said
on the console too), and which SCRIPT ERRORs only the after version showed
(core/diffcheck/runs.py). Everything goes to a folder of its own
(``<NightPlay's place for the repository>/diff/<when>/``): the writer's place, the tests, the
logs, report.md and report.json. The person's game folder and git history are only read.

The judge's "not found" is said as "same" only when every run reported every test function the
writer wrote and every after run ran; otherwise it is "undecided" (review rc19d J). A writer
that wrote no tests is told as that, with what it said last, and no gate runs (review A). The
repository's copies (the writer's tree, the runs' trees) are removed when it ends (review C).

Exit 0 with a report ("changed" or "same"), 1 when the gate did not pass the tests, 2 for a
project, ref or change that cannot be used, 3 when git, Godot or the writer cannot start, 4 when
the runs cannot say whether anything changed (the version before did not run its tests to the
end too: ADR-0142 addendum 3), 5 when the writer wrote no tests.

With ``twice`` (ADR-0147) two writers write apart, each try a whole D in
``<when>/try-<n>/``, and apps/cli/diff_twice.py puts their answers together
(core/diffcheck/twice.py: a change when either told one) in ``<when>/report.md``, with the try
that told it.

With ``retry_gate`` (ADR-0150; on by default for Unity alone, ADR-0161 addendum 27) tests
the gate did not pass are written once more by a
second writer in ``<when>/writer-2/``, with the same time limit and budget, and its tests are
the ones gated and run; tests the gate passed are used as they are, and a writer that wrote none
is not asked again.

The judging (the runs on both versions and the report) is apps/cli/diff_judge.py, the look at
both versions' project.godot apps/cli/diff_project.py (this file had passed 400
lines), one writer's D in its place apps/cli/diff_go.py and the options and exit codes
apps/cli/diff_options.py (it reached 400 lines again).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import replace
from datetime import datetime
from functools import partial
from pathlib import Path

from apps.cli.diff_go import try_diff
from apps.cli.diff_judge import Change
from apps.cli.diff_judge import writer_record as writer_record  # where it was
from apps.cli.diff_options import WRITER_MINUTES as WRITER_MINUTES
from apps.cli.diff_options import DiffExit as DiffExit
from apps.cli.diff_options import DiffOptions as DiffOptions
from apps.cli.diff_project import without_project
from apps.cli.godot_project import ProjectError, load_godot_project, project_folder
from apps.cli.run import ExitCode
from apps.cli.twin_quick import default_place
from apps.cli.unity_warm import warm_home
from core.i18n import Msg, t
from core.ports import ClockPort
from core.ports_host import ProcessSweepPort
from core.ports_loop import AgentPort, ChangeTextPort, VersionError, VersionPort
from core.schema import DefinitionError

FOLDER = "diff"


def execute_diff(
    options: DiffOptions,
    *,
    echo: Callable[[str], None],
    environ: Mapping[str, str],
    versions_for: Callable[[Path], VersionPort],  # Godot's executable -> its versions
    changes: ChangeTextPort,
    # (the writer's place, the person's repository it may not read) -> its writer
    agent_for: Callable[[Path, Path], AgentPort],
    sweeper: ProcessSweepPort,
    clock: ClockPort,
    now: Callable[[], str] = lambda: f"{datetime.now():%Y%m%d-%H%M%S}",
    # a Unity game's (Unity.exe, its test platform) -> its versions (ADR-0161 addendum 1)
    unity_versions_for: Callable[[Path, str], VersionPort] | None = None,
) -> int:
    from apps.cli.diff_stages import refusal

    refused = refusal(options)
    if refused:
        echo(refused)
        return ExitCode.DEFINITION
    engine = _engine(options, environ, echo, versions_for, unity_versions_for)
    if isinstance(engine, int):
        return engine
    name, game, executable, make_versions = engine
    found = _change(options, game, changes, environ, echo, now)
    if isinstance(found, int):
        return found
    change, diff = replace(found[0], engine=name), found[1]
    if options.retry_gate is None:  # on for Unity unless turned off (ADR-0161 addendum 27)
        options = replace(options, retry_gate=name == "unity")
    if name == "unity":  # one Library kept per game between D runs (ADR-0161 addendum 10)
        root = options.work or default_place(change.top, environ)
        change = replace(change, warm=warm_home(root, change.top, change.inside))
    versions = make_versions()
    missing = without_project(options, change, versions, echo)
    if missing is not None:
        return missing
    run = partial(try_diff, options, executable, diff=diff, versions=versions,
                  agent_for=agent_for, sweeper=sweeper, clock=clock, echo=echo)  # fmt: skip
    if not options.twice:
        return run(change)
    from apps.cli.diff_twice import run_twice

    return run_twice(change.place, lambda place: run(replace(change, place=place)), echo=echo)


def _engine(
    options: DiffOptions,
    environ: Mapping[str, str],
    echo: Callable[[str], None],
    versions_for: Callable[[Path], VersionPort],
    unity_versions_for: Callable[[Path, str], VersionPort] | None,
) -> tuple[str, Path, Path, Callable[[], VersionPort]] | int:
    """The game's engine, its folder, its executable and how to make its versions; or the exit
    code when its settings cannot be used. Godot's as before; Unity's (ADR-0161 addendum 1)
    when the settings say unity, or a Unity project has no Godot project beside it."""
    from apps.cli.diff_testfw import bundled_version
    from apps.cli.unity_project import (
        engine_of,
        find_unity_project,
        framework_line,
        load_unity_project,
        unity_fix,
    )

    folder = project_folder(options.project)  # game/ below the top is found, as init does
    if engine_of(folder) != "unity":
        try:
            project = load_godot_project(folder, environ)
        except (ProjectError, DefinitionError) as error:
            echo(str(error))
            return ExitCode.DEFINITION
        godot = project.executable
        return "godot", project.game, godot, lambda: versions_for(godot)
    game = find_unity_project(folder)
    try:
        if game is None:
            raise ProjectError(t(Msg.UNITY_NO_PROJECT, path=str(folder)))
        unity = load_unity_project(game, environ)
    except (ProjectError, DefinitionError) as error:
        echo(str(error))
        return ExitCode.DEFINITION
    if not unity.executable.is_file() or unity_versions_for is None:
        echo(t(Msg.UNITY_MISSING, version=unity.version, path=str(unity.executable)))
        echo(unity_fix(unity.version, environ))
        return ExitCode.DEFINITION
    framework = framework_line(unity.game)  # the writer's tests cannot compile without it
    shipped = options.add_test_framework and bundled_version(unity.executable) is not None
    if framework.mark != "ok" and not shipped:  # added to the copies otherwise (addendum 33)
        echo(f"{framework.seen}\n{framework.fix}")
        return ExitCode.DEFINITION
    made = unity_versions_for
    return "unity", unity.game, unity.executable, lambda: made(unity.executable, unity.platform)


def _change(
    options: DiffOptions,
    game: Path,
    changes: ChangeTextPort,
    environ: Mapping[str, str],
    echo: Callable[[str], None],
    now: Callable[[], str],
) -> tuple[Change, str] | int:
    """The two commits and the diff between them, or the exit code when they cannot be used."""
    try:
        top = changes.toplevel(game)
    except VersionError:
        echo(t(Msg.TWIN_QUICK_NOT_GIT, path=str(game)))
        return ExitCode.DEFINITION
    commits = []
    for ref in (options.before, options.after):
        try:
            commits.append(changes.resolve(top, ref))
        except VersionError as error:
            echo(t(Msg.DIFF_BAD_REF, ref=ref, detail=str(error)))
            return ExitCode.DEFINITION
    try:
        diff = changes.diff_text(top, commits[0], commits[1])
    except VersionError as error:
        echo(t(Msg.WRITE_CANNOT_RUN, detail=str(error)))
        return ExitCode.ENVIRONMENT
    if not diff.strip():
        echo(t(Msg.DIFF_NO_CHANGE, before=options.before, after=options.after))
        return ExitCode.DEFINITION
    try:  # git's top and Python's path may differ: subst drives, junctions (review D)
        inside = game.resolve().relative_to(top.resolve()).as_posix()
    except ValueError:
        echo(t(Msg.DIFF_GAME_OUTSIDE, game=str(game.resolve()), top=str(top.resolve())))
        return ExitCode.DEFINITION
    given = options.place.resolve() if options.place is not None else None
    place = given or (options.work or default_place(top, environ)).resolve() / FOLDER / now()
    if place.is_relative_to(top.resolve()):  # the writer may read nothing of the repository
        echo(t(Msg.DIFF_PLACE_INSIDE, path=str(top.resolve())))
        return ExitCode.DEFINITION
    named, number = place, 1
    while given is None and named.exists():  # two runs started in one second (review L)
        number += 1
        named = place.with_name(f"{place.name}-{number}")
    return Change(top, commits[0], commits[1], inside, named), diff
