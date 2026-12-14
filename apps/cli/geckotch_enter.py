"""``nightplay geckotch enter``: a tape as the way in to observe tests (ADR-0086).

Each run opens the game as the recording did, plays the tape up to frame N and stops it
there, then (when the replay went through the recording's states up to N) runs the entry
tests in that game, from that state, advancing its frames until they are done or out of
time. Its log, ``<out>/<name>-<i>.log``, is the shape ``observe-judge`` reads: the tape's
divergence as one value (``np.tape.diverged_at``), the tests' lines when it did not
diverge, ``NP_EXIT <code>`` last (124: the tests ran out of time). The replay's own tape
goes beside it (``<name>-<i>.tape.jsonl``). The runs go one after another: a drawn game
takes the window and the mouse.

``--snapshot`` runs once and writes the scene's tree at N (``<name>.snapshot.txt``): what
the entry tests' writer is given.
"""

from __future__ import annotations

import contextlib
import json
import os
import shutil
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from pathlib import Path

from adapters.clock_system import SystemClock
from adapters.device_godot import GodotConfig, GodotGame, sync_addon
from apps.cli.geckotch import _load
from apps.cli.geckotch_play import (
    SettingsChangedError,
    TapeGamePort,
    TapeRunError,
    WindowChangedError,
    begin_replay,
    play_to,
)
from apps.cli.godot_import import default_importer, import_if_new
from apps.cli.godot_project import RUNS_FOLDER, GodotProject, game_config
from apps.cli.run import ExitCode, new_run_folder
from core.i18n import Msg, t
from core.ports import (
    ClockPort,
    DeviceUnavailableError,
    GameStoppedError,
    ProbeCommandError,
    RunEnvironmentError,
)
from core.tape.entry import EntryError, Values, check_frame, divergence, entry_lines, log_text
from core.tape.model import Tape, TapeError, parse_tape
from core.tape.perturb import FINAL_KEY, PerturbError, final_print, parse_perturb, shifted

ENTRY_FOLDER = "nightplay_entry"  # in the game: res://nightplay_entry
OBSERVER = Path(__file__).resolve().parents[2] / "godot_addon" / "observe" / "np_observe.gd"
START, POLL = "np.entry.start", "np.entry.poll"
STDOUT_LOG = "godot_stdout.log"  # where the launcher puts the game's stdout
_RUN_ERRORS = (TapeRunError, DeviceUnavailableError, GameStoppedError, ProbeCommandError, OSError)

TapeGameFactory = Callable[[GodotConfig, ClockPort], TapeGamePort]


TIMED_OUT = 124  # what `timeout` says, and what observe-judge reads as "stopped"


@dataclass(frozen=True)
class EnterOptions:
    tape: Path
    frame: int  # N: the frame the tape stops at, where the tests begin
    tests: Path  # the entry tests (test_*.gd); not needed for a snapshot
    out: Path
    name: str = "base"  # the logs' name: base, hb-ngt03, ...
    project: Path | None = None  # the game copy (its nightplay/ glue); default: the tape's
    runs: int = 3
    headless: bool = False  # a drawn replay is the one that matches (G1)
    snapshot: bool = False
    time_limit_s: float = 100.0  # the entry tests' frames, at the game's fps
    godot: Path | None = None  # another Godot than the project's
    desktop: str = ""  # a hidden desktop's name to run the game on (ADR-0087)
    # runs at once: only on a hidden desktop or headless (on the person's screen each drawn
    # game takes the window and the mouse); three at once matched 3/3 (PM 11/26)
    parallel: int = 1
    # Replay only (the measurer, 11/26): the tape to its last frame, no entry tests; the log
    # holds where the replay first diverged, one value. ``frame`` 0 means the tape's end.
    replay_only: bool = False
    # Replay only, shaken (PM 11/27): shift+1, shift-1, saveload[@N] (core/tape/perturb.py);
    # each log holds the last state as np.tape.final
    perturb: str = ""


@dataclass(frozen=True)
class EntryOutcome:
    diverged_at: int | None
    finished: bool  # the tests said they were done within their frames
    values: Values = ()  # what differed where it diverged (PM 11/28)


def enter_tape(
    game: TapeGamePort,
    original: Tape,
    tape_path: Path,
    out: Path,
    *,
    frame: int,
    tests: str,
    render: bool,
    chunk: int,
    limit_frames: int,
    snapshot: bool = False,
    replay_only: bool = False,
    saveload_at: int | None = None,
) -> EntryOutcome:
    """Play ``original`` to ``frame``, then run the entry tests in ``tests`` (a res://
    folder) when the replay matched the recording up to there. The game is closed after.
    ``saveload_at``: the game saves and loads itself at that frame on the way."""
    try:
        begin_replay(game, original, tape_path, out, render=render)
        reached = 0
        if saveload_at is not None and 0 < saveload_at < frame:
            reached = play_to(game, saveload_at, chunk)
            state = out.with_suffix(".state.cfg")
            game.save_state(str(state))
            game.load_state(str(state))
        reached = play_to(game, frame, chunk, reached)
        game.tape_finish()
        replayed = parse_tape(out.read_text(encoding="utf-8"))
        diverged, values = divergence(original, replayed, frame)
        if diverged is not None or replay_only:
            return EntryOutcome(diverged, True, values)
        started = game.run_command(START, {"dir": tests, "snapshot": snapshot})
        if isinstance(started, str) and started.startswith("error"):
            raise TapeRunError(f"{START}: {started}")
        last = reached + limit_frames
        while reached < last:
            done = game.run_command(POLL, {})
            if isinstance(done, dict) and done.get("done") is True:
                return EntryOutcome(None, True)
            reached = game.advance(min(chunk, last - reached), ()).frame
        done = game.run_command(POLL, {})
        return EntryOutcome(None, isinstance(done, dict) and done.get("done") is True)
    finally:
        with contextlib.suppress(RunEnvironmentError, GameStoppedError):
            game.close()


def execute_enter(
    options: EnterOptions,
    *,
    echo: Callable[[str], None],
    environ: Mapping[str, str] = os.environ,
    factory: TapeGameFactory | None = None,
    clock: ClockPort | None = None,
    addon: Callable[[Path], object] = sync_addon,
    importer: Callable[[Path, Path, Path], object] | None = None,
) -> int:
    clock = clock or SystemClock()
    try:
        original = parse_tape(options.tape.read_text(encoding="utf-8"))
        if options.replay_only and options.frame == 0 and original.end is not None:
            options = replace(options, frame=original.end.frames)  # to the tape's end
        check_frame(original, options.frame)
    except (OSError, TapeError, EntryError) as error:
        echo(t(Msg.GECKOTCH_BAD_TAPE, path=str(options.tape), detail=str(error)))
        return ExitCode.DEFINITION
    tests = sorted(options.tests.glob("test_*.gd")) if options.tests.is_dir() else []
    if options.replay_only:
        tests = []
    if not tests and not options.snapshot and not options.replay_only:
        echo(t(Msg.GECKOTCH_ENTER_NO_TESTS, path=str(options.tests)))
        return ExitCode.DEFINITION
    loaded = _load(options.project or options.tape.resolve().parent.parent.parent, environ, echo)
    if loaded is None:
        return ExitCode.DEFINITION
    project, _ = loaded
    folder = project.game / ENTRY_FOLDER
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    for test in tests:
        shutil.copyfile(test, folder / test.name)
    shutil.copyfile(OBSERVER, folder / OBSERVER.name)
    addon(project.game)  # the probe must be the one this NightPlay carries (np.entry)
    executable = options.godot or project.executable
    if not import_if_new(project, executable, clock=clock, echo=echo,
                         importer=importer or _import):  # fmt: skip
        return ExitCode.ENVIRONMENT
    options.out.mkdir(parents=True, exist_ok=True)
    try:
        shake = parse_perturb(options.perturb) if options.perturb else None
    except PerturbError as error:
        echo(t(Msg.GECKOTCH_BAD_TAPE, path=str(options.tape), detail=str(error)))
        return ExitCode.DEFINITION
    if shake is not None and shake.shift:  # a shifted copy is played; the original compared
        played = options.out / f"{options.tape.stem}.{shake.name}.jsonl"
        played.write_text(shifted(options.tape.read_text(encoding="utf-8"), shake.shift),
                          encoding="utf-8")  # fmt: skip
        options = replace(options, tape=played)
    runs = 1 if options.snapshot else options.runs
    parallel = min(options.parallel, runs)
    if parallel > 1 and not options.desktop and not options.headless:
        echo(t(Msg.GECKOTCH_ENTER_ONE_AT_A_TIME, parallel=parallel))
        parallel = 1
    # made one by one before any run starts: each run its own folder
    log_dirs = [new_run_folder(project.glue / RUNS_FOLDER / "geckotch", clock) for _ in range(runs)]

    def one(index: int) -> tuple[int, str]:
        config = replace(game_config(project, log_dirs[index - 1]), hidden_desktop=options.desktop)
        if options.godot is not None:
            config = replace(config, executable=options.godot)
        return _one_run(options, project, original, config, index, runs, factory, clock)

    if parallel == 1:  # one at a time: each run is said as it ends, and a failure stops them
        for index in range(1, runs + 1):
            code, said = one(index)
            echo(said)
            if code != ExitCode.OK:
                return code
        return ExitCode.OK
    with ThreadPoolExecutor(max_workers=parallel) as pool:
        results = list(pool.map(one, range(1, runs + 1)))
    for _, said in results:  # in the runs' order
        echo(said)
    return next((code for code, _ in results if code != ExitCode.OK), ExitCode.OK)


def _one_run(
    options: EnterOptions,
    project: GodotProject,
    original: Tape,
    config: GodotConfig,
    index: int,
    runs: int,
    factory: TapeGameFactory | None,
    clock: ClockPort,
) -> tuple[int, str]:
    """One run of the tape and its entry tests: its exit code and what it says."""
    game = (factory or _real)(config, clock)
    tape_out = options.out / f"{options.name}-{index}.tape.jsonl"
    fps = project.settings.fixed_fps
    try:
        outcome = enter_tape(game, original, options.tape, tape_out, frame=options.frame,
                             tests=f"res://{ENTRY_FOLDER}", render=not options.headless,
                             chunk=project.settings.chunk_frames,
                             limit_frames=round(options.time_limit_s * fps),
                             snapshot=options.snapshot,
                             replay_only=options.replay_only,
                             saveload_at=_saveload_at(options, original))  # fmt: skip
    except (WindowChangedError, SettingsChangedError) as error:
        return ExitCode.FAILED, t(Msg.GECKOTCH_FAILED, detail=str(error))
    except (*_RUN_ERRORS, TapeError) as error:
        return ExitCode.ENVIRONMENT, t(Msg.GECKOTCH_FAILED, detail=str(error))
    stdout = config.log_dir / STDOUT_LOG
    lines = entry_lines(stdout.read_text("utf-8", "replace") if stdout.is_file() else "")
    if options.snapshot:
        text = "\n".join(lines or ()) + "\n"
        (options.out / f"{options.name}.snapshot.txt").write_text(text, encoding="utf-8")
        said = t(Msg.GECKOTCH_ENTER_SNAPSHOT, frame=options.frame, count=len(lines or ()),
                 path=str(options.out / f"{options.name}.snapshot.txt"))  # fmt: skip
        return (ExitCode.OK if outcome.diverged_at is None else ExitCode.FAILED), said
    code = 0 if outcome.finished else TIMED_OUT
    log = options.out / f"{options.name}-{index}.log"
    text = log_text(outcome.diverged_at, lines or (), exit_code=code, values=outcome.values)
    final_same = False
    if options.perturb:  # the last state, one value across versions (PM 11/27)
        final = final_print(tape_out.read_text(encoding="utf-8")) if tape_out.is_file() else None
        recorded = original.fingerprints[-1].values if original.fingerprints else None
        final_same = final is not None and final == recorded
        body = text.splitlines()
        body.insert(len(body) - 1, f"OBSERVE\t{FINAL_KEY}\t{json.dumps(final, sort_keys=True)}")
        text = "\n".join(body) + "\n"
    log.write_text(text, "utf-8")
    return ExitCode.OK, _said(options, index, runs, outcome, log, final_same)


def _saveload_at(options: EnterOptions, original: Tape) -> int | None:
    if not options.perturb or not options.perturb.startswith("saveload"):
        return None
    at = parse_perturb(options.perturb).saveload_at or 0
    end = original.end.frames if original.end is not None else options.frame
    return at if at > 0 else end // 2


def _said(
    options: EnterOptions,
    index: int,
    runs: int,
    outcome: EntryOutcome,
    log: Path,
    final_same: bool = False,
) -> str:
    if outcome.diverged_at is not None and options.replay_only and not options.perturb:
        return t(Msg.GECKOTCH_REPLAY_ONLY_DIVERGED, name=options.name, index=index, total=runs,
                 frame=outcome.diverged_at, path=str(log))  # fmt: skip
    if outcome.diverged_at is not None:
        return t(Msg.GECKOTCH_ENTER_DIVERGED, name=options.name, index=index, total=runs,
                 frame=outcome.diverged_at, entry=options.frame, path=str(log))  # fmt: skip
    if options.perturb:  # shaken: is the last state the recording's? (PM 11/27)
        key = Msg.GECKOTCH_PERTURB_SAME if final_same else Msg.GECKOTCH_PERTURB_DIFFERS
        return t(key, name=options.name, index=index, total=runs, perturb=options.perturb,
                 path=str(log))  # fmt: skip
    if options.replay_only:  # no entry tests ran: only the tape (11/27, the words said they did)
        return t(Msg.GECKOTCH_REPLAY_ONLY_SAME, name=options.name, index=index, total=runs,
                 entry=options.frame, path=str(log))  # fmt: skip
    key = Msg.GECKOTCH_ENTER_RAN if outcome.finished else Msg.GECKOTCH_ENTER_TIMEOUT
    return t(key, name=options.name, index=index, total=runs, entry=options.frame, path=str(log))


def _import(executable: Path, game: Path, log: Path) -> None:
    default_importer(executable, game, log)


def _real(config: GodotConfig, clock: ClockPort) -> TapeGamePort:
    return GodotGame(config, clock)
