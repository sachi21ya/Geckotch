"""``nightplay write``: one test writer in a place of its own (ADR-0088).

The writers of v4 and G3 as a stage; v6 was measured with them. Each writer gets its own folder
``--out`` (new, outside the notes) with:
- ``tree/``: the game at ``--ref`` (``git archive``, no .git), NightPlay's files taken out,
  and the helper np_observe.gd in the tests folder (``ai_tests/``); the writer works in the
  project's folder of it;
- ``bin/godot``: its Godot, a wrapper that gives every Godot it starts a user:// of its own
  (``appdata/``);
- ``tmp/``: its temporary files;
- ``manifest.json``: the game's files as handed out (the gate compares with it), taken after
  one ``godot --import`` of the base, as the writer's Godot: an import writes project.godot (the
  buses' default, a plugin's autoload), which is not the writer's change (seen 11/28);
- ``write.jsonl``: its transcript; ``write.json``: how it went.
The request (``--request``, v6's template by default: apps/cli/templates/writer-obs.md) gets
its marks: @GAME@, @TOOL@, @TMP@. Once the writer ended (or ran out of time: what it wrote is
kept, as G3), the Godot processes it started are stopped, and only those (their command line
holds its folder), each with what it started.

D (``nightplay diff``, ADR-0142): ``changed`` (the change as the writer is given it) is copied
to ``material/changed.md``, the request's @CHANGED@, as loop-harness's ``--changed`` did; it is
not an option of the ``write`` command.

The testers' port of loop-harness 614ef9e: observe tests only, with no measuring lock (the team's
own), no entry tests, and none of W's or W2's given tests and lists.

Exit 0 when the writer ran (the gate says whether its tests are kept), 2 for a place that is
used or in the notes, a request that misses a value, 3 when git or the writer cannot start.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from apps.cli.diff_drop import DROPPED, drop_plan, keep, take_out
from apps.cli.diff_testfw import ADDED as TEST_FRAMEWORK_ADDED
from apps.cli.diff_testfw import add_to_writer
from apps.cli.engine_layout import GODOT, layout_of
from apps.cli.run import ExitCode
from apps.cli.unity_warm import warm_start
from core.i18n import Msg, t
from core.loop.deny import NOTES_FOLDER
from core.loop.write import fill_request
from core.ports import ClockPort
from core.ports_host import ProcessSweepPort
from core.ports_loop import AgentPort, Exported, MakeError, VersionError, VersionPort
from core.unity.project import OBSERVE_PACKAGE, UNITY_OWN, observe_installed

NOTES = NOTES_FOLDER  # the developers' notes folder; "" in the testers' release
REPORT = "write.json"
MANIFEST = "manifest.json"
DROPPED_IMPORT = "import.dropped.log"  # the import that said errors in code taken out
# how the version before was made into the writer's tree: D runs that version's tests in that
# tree on Unity (ADR-0161 addendum 21), and still says whether its LFS files were pointers
EXPORTED = "exported.json"
IMPORT_LIMIT_S = 300.0  # one import of the base (caee5e6: 18-20 s)
IMPORT_FAILED = 124
# As apps/cli/observe_run.py at 614ef9e: the observe tests' folder and runner, and NightPlay's
# files, which are taken out of every tree (run2.sh, par.sh)
RUN_FILE = GODOT.runner
TESTS = GODOT.tests
SCRIPT = GODOT.script
TAKEN_OUT = ("nightplay", "addons/nightplay")
WARNED_HEAD = 100  # characters of git archive's first warning said
OBSERVER = GODOT.helper


@dataclass(frozen=True)
class WriteOptions:
    repo: Path
    ref: str
    out: Path  # the writer's own folder, new
    request: Path  # the request's template
    godot: Path
    project_dir: str = ""  # the project's folder in the tree; "": the one project.godot
    minutes: float = 60.0
    changed: Path | None = None  # D: the change as the writer reads it, the request's @CHANGED@
    # D's second writer on Unity: why the gate did not pass the first's tests, after the
    # request (apps/cli/gate_note.py; ADR-0161 addendum 25)
    note: str = ""
    engine: str = "godot"  # whose layout the tests take (ADR-0161 addendum 1)
    warm: Path | None = None  # the game's kept Unity Library's folder (ADR-0161 addendum 10)
    # D on Unity: errors only in code the players never get taken out (ADR-0161 addendum 32)
    drop_editor: bool = False
    # D on Unity: the Test Framework the Editor ships added when the game does not list it
    # (ADR-0161 addendum 33)
    add_test_framework: bool = False


def warned_line(said: str) -> str | None:
    """git archive's warnings in one line, their count and the first; None when it
    warned of nothing."""
    lines = [line.strip() for line in said.splitlines() if line.strip()]
    if not lines:
        return None
    head = lines[0] if len(lines[0]) <= WARNED_HEAD else lines[0][:WARNED_HEAD] + "…"
    return t(Msg.DIFF_GIT_WARNED, count=len(lines), head=head)


def export_said(exported: Exported) -> list[str]:
    """What making a tree is to say: git's warnings in one line, and that git LFS files were
    left as their pointers (ADR-0160)."""
    warned = warned_line(exported.warned)
    return ([warned] if warned else []) + ([t(Msg.DIFF_LFS_POINTERS)] if exported.pointers else [])


def files_of(game: Path, engine: str = "godot") -> dict[str, str]:
    """Every file under ``game`` -> its sha1 (posix paths relative to it). On Unity, not the
    folders Unity makes for itself (Library, Temp, ...): the gate never compares them, and a
    large game's Library is gigabytes to read (ADR-0161 addendum 12)."""
    skip = set(UNITY_OWN) if engine == "unity" else set()
    found: list[Path] = []
    for folder, dirs, names in os.walk(game):
        if Path(folder) == game:
            dirs[:] = [name for name in dirs if name not in skip]
        found.extend(Path(folder) / name for name in names)  # is_file below, as rglob had it
    return {
        path.relative_to(game).as_posix(): hashlib.sha1(path.read_bytes()).hexdigest()
        for path in sorted(found)
        if path.is_file()  # a path Windows cannot open (past 260 characters) is left out
    }


def execute_write(
    options: WriteOptions,
    *,
    versions: VersionPort,
    agent: AgentPort,
    sweeper: ProcessSweepPort,
    clock: ClockPort,
    echo: Callable[[str], None],
) -> int:
    game = prepare_write(options, versions=versions, echo=echo)
    if isinstance(game, int):
        return game
    return run_writer(options, game, agent=agent, sweeper=sweeper, clock=clock, echo=echo)


def prepare_write(
    options: WriteOptions, *, versions: VersionPort, echo: Callable[[str], None]
) -> Path | int:
    """The writer's place up to its request and manifest: the tree, its one Godot import. The
    game's folder in the tree, or the exit code. D's ``--stage prepare`` stops here (ADR-0157)."""
    out = options.out
    problem = _place_problem(options)
    if problem:
        echo(t(Msg.WRITE_BROKEN, detail=problem))
        return ExitCode.DEFINITION
    tree, tmp = out / "tree", out / "tmp"
    layout = layout_of(options.engine)
    try:
        found = [options.project_dir] if options.project_dir else versions.project_dirs(
            options.repo, options.ref)  # fmt: skip
        if len(found) != 1:
            listed = ", ".join(found) or "none"
            echo(t(Msg.WRITE_BROKEN, detail=f"{layout.project_file}: {listed}"))
            return ExitCode.DEFINITION
        exported = versions.export(options.repo, options.ref, tree)
    except VersionError as error:
        echo(t(Msg.WRITE_CANNOT_RUN, detail=str(error)))
        return ExitCode.ENVIRONMENT
    for line in export_said(exported):
        echo(line)
    (out / EXPORTED).write_text(json.dumps({"lfs_pointers": exported.pointers}) + "\n", "utf-8")
    game = tree / found[0]
    for name in TAKEN_OUT:
        shutil.rmtree(tree / name, ignore_errors=True)
        shutil.rmtree(game / name, ignore_errors=True)
    (game / layout.tests).mkdir(parents=True, exist_ok=True)
    if options.add_test_framework and layout is not GODOT:  # the writer's tests need NUnit
        add_to_writer(game, options.godot, out / TEST_FRAMEWORK_ADDED, echo)
    if layout is GODOT or not _has_observe(game):  # one Observe: the game's package, or a copy
        shutil.copyfile(layout.helper, game / layout.tests / layout.helper.name)
    for folder in (tmp, out / "material", out / "appdata"):
        folder.mkdir(parents=True, exist_ok=True)
    # Godot's writer may be given its Godot; Unity's writer starts no Unity (ADR-0161 addendum 1)
    tool = _wrapper(out, options.godot) if layout is GODOT else options.godot
    warm_start(versions, game, options.warm, echo)  # Unity: the last D's Library first
    failed = _imported(options, versions, game)
    if failed is not None and options.drop_editor and layout is not GODOT:
        again = _imported_without(options, versions, echo, game, layout.tests)
        failed = failed if again == "" else again
    if failed is not None:
        echo(failed)
        return ExitCode.ENVIRONMENT
    values = {"GAME": game.as_posix(), "TOOL": tool.as_posix(), "TMP": tmp.as_posix()}
    if options.changed is not None:  # D (ADR-0142): what the change changed
        shutil.copyfile(options.changed, out / "material" / "changed.md")
        values["CHANGED"] = (out / "material" / "changed.md").as_posix()
    try:
        prompt = fill_request(options.request.read_text(encoding="utf-8"), values)
    except (OSError, ValueError) as error:
        echo(t(Msg.WRITE_BROKEN, detail=str(error)))
        return ExitCode.DEFINITION
    (out / "request.md").write_text(prompt + options.note, encoding="utf-8")
    manifest = files_of(game, options.engine)
    (out / MANIFEST).write_text(json.dumps(manifest, indent=1) + "\n", encoding="utf-8")
    return game


def _has_observe(game: Path) -> bool:
    """Whether a Unity game has the Observe package already (embedded or in its manifest): a
    copy of Observe.cs beside it would define Geckotch.Observe twice (CS0433)."""
    manifest = game / "Packages" / "manifest.json"
    text = manifest.read_text(encoding="utf-8") if manifest.is_file() else None
    return observe_installed(text, (game / "Packages" / OBSERVE_PACKAGE / "package.json").is_file())


def run_writer(
    options: WriteOptions,
    game: Path,
    *,
    agent: AgentPort,
    sweeper: ProcessSweepPort,
    clock: ClockPort,
    echo: Callable[[str], None],
) -> int:
    """The writer on a prepared place (its request.md, as prepare_write wrote it): no Godot of
    its own here. D's ``--stage write`` is this alone (ADR-0157)."""
    out = options.out
    prompt = (out / "request.md").read_text(encoding="utf-8")
    echo(t(Msg.WRITE_START, out=str(out), minutes=f"{options.minutes:g}"))
    began = clock.monotonic()
    try:
        finished = agent.run(prompt, cwd=game, transcript=out / "write.jsonl",
                             timeout_s=options.minutes * 60)  # fmt: skip
    except MakeError as error:
        echo(t(Msg.WRITE_CANNOT_RUN, detail=str(error)))
        return ExitCode.ENVIRONMENT
    finally:
        killed = sweeper.kill_matching(out.as_posix())  # its Godot only: they hold its folder
    seconds = clock.monotonic() - began
    layout = layout_of(options.engine)
    written = layout.written(game / layout.tests)
    report = {"format": "nightplay/write@1", "kind": "ai", "repo": options.repo.as_posix(),
              "ref": options.ref, "game": game.as_posix(), "tests": layout.tests,
              "engine": layout.engine,
              "request_sha1": hashlib.sha1(prompt.encode("utf-8")).hexdigest(),
              "exit": finished.exit_code, "timed_out": finished.timed_out,
              "seconds": round(seconds, 1), "files": written, "killed": killed}  # fmt: skip
    (out / REPORT).write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", "utf-8")
    if layout is GODOT:
        echo(t(Msg.WRITE_DONE, files=len(written), minutes=f"{seconds / 60:.0f}", killed=killed,
               path=str(out / REPORT)))  # fmt: skip
    else:  # Unity's writer starts no Unity: no count of stopped processes
        echo(t(Msg.WRITE_DONE_UNITY, files=len(written), minutes=f"{seconds / 60:.0f}",
               path=str(out / REPORT)))  # fmt: skip
    return ExitCode.OK


def _place_problem(options: WriteOptions) -> str:
    out = options.out
    if NOTES and NOTES in out.resolve().as_posix().lower():
        return f"{out}: a writer's place must be outside the notes (the writer may not read them)"
    if out.exists() and any(out.iterdir()):
        return f"{out} is used already: every writer gets a new place"
    if options.changed is not None and not options.changed.is_file():
        return f"{options.changed}: no change for the writer to read"
    return ""


def _wrapper(out: Path, godot: Path) -> Path:
    """``bin/godot``: the writer's Godot, with a user:// of its own (bash: the writer's shell)."""
    appdata = (out / "appdata").as_posix()
    tool = out / "bin" / "godot"
    tool.parent.mkdir(parents=True, exist_ok=True)
    tool.write_text(
        "#!/bin/bash\n"
        "# This writer's Godot (nightplay write, ADR-0088): its own user://, never the player's.\n"
        f"export APPDATA='{appdata}' LOCALAPPDATA='{appdata}/local'\n"
        f"exec '{godot.as_posix()}' \"$@\"\n",
        encoding="utf-8",
        newline="\n",
    )
    return tool


def _imported(
    options: WriteOptions, versions: VersionPort, game: Path, *, tries: int = 2
) -> str | None:
    """The base imported once before the manifest (a second try when the first fails, as the
    runs do, ADR-0041): None, or what to say when it was not."""
    out = options.out
    code: int | None = None
    for _try in range(tries):
        try:
            code = versions.import_once(game, out / "import.log", out / "appdata", IMPORT_LIMIT_S)
        except VersionError as error:  # Unity said why it cannot go on (licence, crash, open)
            return t(Msg.WRITE_CANNOT_RUN, detail=str(error))
        if code == 0:
            return None
    failed = IMPORT_FAILED if code is None else code
    said = "godot --import" if options.engine != "unity" else "Unity -batchmode -quit"
    return t(Msg.WRITE_CANNOT_RUN, detail=f"{said}: {failed} ({out / 'import.log'})")


def _imported_without(
    options: WriteOptions,
    versions: VersionPort,
    echo: Callable[[str], None],
    game: Path,
    tests: str,
) -> str | None:
    """Unity: when every compiler error of the import is in code the players never get, those
    files taken out and the import tried once more (ADR-0161 addendum 32): None when it went
    through, or what to say; "" when nothing was taken out."""
    log = options.out / "import.log"
    files = drop_plan(log, game, tests)
    if files is None:
        return ""
    take_out(game, files)
    keep(options.out / DROPPED, files, echo)
    try:  # the errors that were, apart from the next; a copy: Unity may still hold the log
        shutil.copyfile(log, options.out / DROPPED_IMPORT)
    except OSError as error:  # said, and the import goes on: no wait, no try again
        echo(t(Msg.DIFF_EDITOR_LOG_NOT_COPIED, path=str(log), detail=str(error)))
    return _imported(options, versions, game, tries=1)
