"""``nightplay geckotch record`` and ``replay``: a person's play on a tape (ADR-0064)."""

from __future__ import annotations

import json
import os
import random
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Literal

from adapters.clock_system import SystemClock
from adapters.device_godot import GodotConfig, GodotGame
from apps.cli.checkpoint import game_commit
from apps.cli.geckotch_play import (
    SettingsChangedError,
    TapeGamePort,
    TapeRunError,
    WindowChangedError,
    record_tape,
    replay_tape,
)
from apps.cli.godot_import import Importer, import_if_new
from apps.cli.godot_project import (
    RUNS_FOLDER,
    GodotProject,
    ProjectError,
    game_config,
    load_godot_project,
)
from apps.cli.run import ExitCode, new_run_folder
from core.explore import to_inputs
from core.explore.model import plan_moves
from core.i18n import Msg, t
from core.model import FrameInput
from core.ports import ClockPort, DeviceUnavailableError, GameStoppedError, ProbeCommandError
from core.schema import DefinitionError
from core.tape.config import TapeConfig, TapeConfigError, load_tape_config
from core.tape.model import Tape, TapeError, compare, pace, parse_tape

CONFIG_FILE = "geckotch.yaml"
TAPES_FOLDER = "tapes"
BOT_FRAMES = 9000  # 2.5 minutes at 60 fps
VALUES_SHOWN = 3  # the differing values told, each cut to VALUE_CHARS (ADR-0096)
VALUE_CHARS = 300
EVENTS_SHOWN = 8

TapeGameFactory = Callable[[GodotConfig, ClockPort], TapeGamePort]
_RUN_ERRORS = (TapeRunError, DeviceUnavailableError, GameStoppedError, ProbeCommandError, OSError)


@dataclass(frozen=True)
class RecordOptions:
    project: Path
    start: str
    seed: int | None = None
    bot: bool = False
    frames: int | None = None
    minutes: float = 30.0
    out: Path | None = None
    desktop: str = ""  # a hidden desktop for a bot's recording (ADR-0087); a person's: ""
    idle_s: float = 0.0  # stop once nothing was pressed this long (the page's recording)


def execute_record(
    options: RecordOptions,
    *,
    echo: Callable[[str], None],
    environ: Mapping[str, str] = os.environ,
    factory: TapeGameFactory | None = None,
    clock: ClockPort | None = None,
    importer: Importer | None = None,
) -> int:
    clock = clock or SystemClock()
    loaded = _load(options.project, environ, echo)
    if loaded is None:
        return ExitCode.DEFINITION
    project, config = loaded
    if not import_if_new(project, project.executable, clock=clock, echo=echo, importer=importer):
        return ExitCode.ENVIRONMENT
    seed = options.seed if options.seed is not None else project.settings.seed
    kind: Literal["person", "bot"] = "bot" if options.bot else "person"
    frames = options.frames if options.frames is not None else (BOT_FRAMES if options.bot else 0)
    inputs = _bot_inputs(project, config, seed, frames) if options.bot else []
    stamp = clock.now().astimezone()
    path = options.out or (
        project.glue / TAPES_FOLDER / f"{stamp:%Y%m%d-%H%M%S}-{options.start}-{kind}.jsonl"
    )
    log_dir = new_run_folder(project.glue / RUNS_FOLDER / "geckotch", clock)
    game_settings = replace(game_config(project, log_dir), audio="live",  # a person hears it
                            hidden_desktop=options.desktop)  # fmt: skip
    game = (factory or _real)(game_settings, clock)
    echo(
        t(
            Msg.GECKOTCH_RECORD_START,
            start=options.start,
            checkpoint=config.starts.get(options.start, "?"),
            seed=seed,
            path=str(path),
        )
    )
    try:
        record_tape(
            game,
            config,
            options.start,
            path,
            seed=seed,
            kind=kind,
            frames=frames,
            inputs=inputs,
            created_at=stamp.isoformat(timespec="seconds"),
            game_commit=game_commit(project.game),
            limit_s=options.minutes * 60,
            fps=project.settings.fixed_fps,
            idle_s=options.idle_s,
        )
        tape = parse_tape(path.read_text(encoding="utf-8"))
    except (*_RUN_ERRORS, TapeError) as error:
        echo(t(Msg.GECKOTCH_FAILED, detail=str(error)))
        return ExitCode.ENVIRONMENT
    return _report_recording(tape, path, echo)


def _report_recording(tape: Tape, path: Path, echo: Callable[[str], None]) -> int:
    result = pace(tape)
    end = tape.end
    if result is None or end is None:
        echo(t(Msg.GECKOTCH_FAILED, detail=f"{path}: no end line (torn: {tape.torn})"))
        return ExitCode.FAILED
    echo(
        t(
            Msg.GECKOTCH_RECORD_DONE,
            path=str(path),
            frames=end.frames,
            seconds=f"{end.real_s:.1f}",
            ratio=f"{result.ratio:.3f}",
            slow=end.slow_frames,
            share=f"{result.slow_share:.2%}",
            max_ms=f"{end.max_frame_ms:.1f}",
            focus=len(tape.focus),
            events=len(tape.events),
        )
    )
    if not result.ok:
        echo(t(Msg.GECKOTCH_PACE_BAD))
        return ExitCode.FAILED
    return ExitCode.OK


def _bot_inputs(
    project: GodotProject, config: TapeConfig, seed: int, frames: int
) -> list[FrameInput]:
    """Random moves from the explore settings; frame 0 has no end before it, so from 1."""
    explore = project.settings.explore.model_copy(
        update={"moves": config.bot_moves, "frames": max(frames - 1, 1)}
    )
    moves = plan_moves(random.Random(f"geckotch-bot:{seed}"), explore)
    return to_inputs(moves, base=1)


def execute_replay(
    tape_file: Path,
    *,
    echo: Callable[[str], None],
    project_dir: Path | None = None,
    repeat: int = 3,
    headless: bool = False,
    environ: Mapping[str, str] = os.environ,
    factory: TapeGameFactory | None = None,
    clock: ClockPort | None = None,
    desktop: str = "",
    importer: Importer | None = None,
) -> int:
    """``desktop``: a hidden desktop's name to run the game on (ADR-0087)."""
    clock = clock or SystemClock()
    try:
        original = parse_tape(tape_file.read_text(encoding="utf-8"))
    except (OSError, TapeError) as error:
        echo(t(Msg.GECKOTCH_BAD_TAPE, path=str(tape_file), detail=str(error)))
        return ExitCode.DEFINITION
    loaded = _load(project_dir or tape_file.resolve().parent.parent.parent, environ, echo)
    if loaded is None:
        return ExitCode.DEFINITION
    project, _ = loaded
    if not import_if_new(project, project.executable, clock=clock, echo=echo, importer=importer):
        return ExitCode.ENVIRONMENT
    mode = "headless" if headless else "drawn"
    runs: list[dict[str, object]] = []
    replays: list[Tape] = []
    for index in range(1, repeat + 1):
        out = tape_file.with_name(f"{tape_file.stem}.replay-{mode}-{index}.jsonl")
        log_dir = new_run_folder(project.glue / RUNS_FOLDER / "geckotch", clock)
        config = replace(game_config(project, log_dir), hidden_desktop=desktop)
        game = (factory or _real)(config, clock)
        try:
            replayed = replay_tape(
                game,
                original,
                tape_file,
                out,
                render=not headless,
                chunk=project.settings.chunk_frames,
            )
        except WindowChangedError as error:
            echo(t(Msg.GECKOTCH_WINDOW_CHANGED, detail=str(error)))
            return ExitCode.FAILED
        except SettingsChangedError as error:
            echo(t(Msg.GECKOTCH_SETTINGS_CHANGED, detail=str(error)))
            return ExitCode.FAILED
        except (*_RUN_ERRORS, TapeError) as error:
            echo(t(Msg.GECKOTCH_FAILED, detail=str(error)))
            return ExitCode.ENVIRONMENT
        replays.append(replayed)
        runs.append(_judge(original, replayed, out, index, repeat, mode, echo))
    same = sum(bool(run["same"]) and bool(run["clean"]) for run in runs)
    agree = sum(compare(replays[0], other).same for other in replays)
    summary = tape_file.with_name(f"{tape_file.stem}.replay-{mode}.json")
    summary.write_text(
        json.dumps(
            {
                "tape": str(tape_file),
                "mode": mode,
                "desktop": "hidden" if desktop else "own",
                "same": same,
                "agree_with_first": agree,
                "runs": runs,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    echo(t(Msg.GECKOTCH_REPLAY_SUMMARY, total=repeat, same=same, agree=agree, path=str(summary)))
    return ExitCode.OK if same == repeat and agree == repeat else ExitCode.FAILED


def _judge(
    original: Tape,
    replayed: Tape,
    out: Path,
    index: int,
    total: int,
    mode: str,
    echo: Callable[[str], None],
) -> dict[str, object]:
    agreement = compare(original, replayed)
    play = replayed.play
    clean = play is not None and play.clean
    if agreement.same:
        echo(
            t(
                Msg.GECKOTCH_REPLAY_SAME,
                index=index,
                total=total,
                mode=mode,
                count=agreement.compared,
            )
        )
    else:
        events = ", ".join(f"{e.frame}:{e.text}" for e in agreement.events[:EVENTS_SHOWN]) or "-"
        echo(
            t(
                Msg.GECKOTCH_REPLAY_DIFFERS,
                index=index,
                total=total,
                mode=mode,
                frame=agreement.first_frame,
                reason=agreement.reason,
                keys=", ".join(agreement.keys) or "-",
                events=events,
            )
        )
        for key, old, new in agreement.values[:VALUES_SHOWN]:  # a changed sound by name
            echo(t(Msg.GECKOTCH_REPLAY_VALUE, key=key, old=old[:VALUE_CHARS],
                   new=new[:VALUE_CHARS]))  # fmt: skip
    if not clean:
        echo(
            t(
                Msg.GECKOTCH_REPLAY_DIRTY,
                index=index,
                total=total,
                mode=mode,
                injected=play.injected if play else "?",
                dispatched=play.dispatched if play else "?",
                frames=list(play.frames_off[:10]) if play else "?",
            )
        )
    return {
        "index": index,
        "out": str(out),
        "same": agreement.same,
        "clean": clean,
        "prints_agreed": agreement.compared,
        "first_frame": agreement.first_frame,
        "reason": agreement.reason,
        "keys": list(agreement.keys),
        "values": [list(one) for one in agreement.values],  # (key, recorded, replayed)
        "events": [{"frame": e.frame, "class": e.cls, "text": e.text} for e in agreement.events],
        "injected": play.injected if play else None,
        "dispatched": play.dispatched if play else None,
        "frames_off": list(play.frames_off) if play else None,
    }


def _load(
    folder: Path, environ: Mapping[str, str], echo: Callable[[str], None]
) -> tuple[GodotProject, TapeConfig] | None:
    try:
        project = load_godot_project(folder, environ)
    except (ProjectError, DefinitionError) as error:
        echo(str(error))
        return None
    config_file = project.glue / CONFIG_FILE
    if not config_file.is_file():
        echo(t(Msg.GECKOTCH_NO_CONFIG, path=str(config_file)))
        return None
    try:
        return project, load_tape_config(config_file.read_text(encoding="utf-8"), str(config_file))
    except TapeConfigError as error:
        echo(str(error))
        return None


def _real(config: GodotConfig, clock: ClockPort) -> TapeGamePort:
    return GodotGame(config, clock)
