"""``nightplay geckotch derive <tape>``: more recordings from one (PM 11/27, core/tape/derive.py).

For each of ``count`` branch points spread over the tape, the recording's inputs from there
on are moved ``step`` frames (later and earlier in turn) and played on the same version; the
play's own prints and the moved inputs make a new recording. It is played once more and
kept in the game's tapes as ``<tape>-d<i>.jsonl`` only when it follows itself, as a person's
recording is (record_run.py). The work goes to a run folder, not to the tapes.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from dataclasses import replace
from pathlib import Path

from apps.cli.geckotch import _RUN_ERRORS, TapeGameFactory, _load, _real
from apps.cli.geckotch_play import replay_tape
from apps.cli.godot_import import Importer, import_if_new
from apps.cli.godot_project import RUNS_FOLDER, game_config
from apps.cli.run import ExitCode, new_run_folder
from core.i18n import Msg, t
from core.ports import ClockPort
from core.tape.derive import derived_tape, plan_variants, varied
from core.tape.model import TapeError, compare, parse_tape
from core.tape.perturb import PerturbError

DEFAULT_COUNT = 4
DEFAULT_STEP = 15  # a quarter of a second at 60 fps


def execute_derive(
    tape_file: Path,
    *,
    count: int = DEFAULT_COUNT,
    step: int = DEFAULT_STEP,
    echo: Callable[[str], None],
    project_dir: Path | None = None,
    environ: Mapping[str, str] = os.environ,
    factory: TapeGameFactory | None = None,
    clock: ClockPort | None = None,
    desktop: str = "",
    importer: Importer | None = None,
) -> int:
    from adapters.clock_system import SystemClock

    clock = clock or SystemClock()
    try:
        text = tape_file.read_text(encoding="utf-8")
        original = parse_tape(text)
    except (OSError, TapeError) as error:
        echo(t(Msg.GECKOTCH_BAD_TAPE, path=str(tape_file), detail=str(error)))
        return ExitCode.DEFINITION
    if original.end is None:
        echo(t(Msg.GECKOTCH_BAD_TAPE, path=str(tape_file), detail="no end line"))
        return ExitCode.DEFINITION
    loaded = _load(project_dir or tape_file.resolve().parent.parent.parent, environ, echo)
    if loaded is None:
        return ExitCode.DEFINITION
    project, _ = loaded
    if not import_if_new(project, project.executable, clock=clock, echo=echo, importer=importer):
        return ExitCode.ENVIRONMENT
    work = new_run_folder(project.glue / RUNS_FOLDER / "geckotch", clock) / "derive"
    work.mkdir(parents=True, exist_ok=True)

    def play(path: Path, out: Path) -> str:
        log_dir = new_run_folder(project.glue / RUNS_FOLDER / "geckotch", clock)
        config = replace(game_config(project, log_dir), hidden_desktop=desktop)
        game = (factory or _real)(config, clock)
        replay_tape(game, parse_tape(path.read_text(encoding="utf-8")), path, out,
                    render=True, chunk=project.settings.chunk_frames)  # fmt: skip
        return out.read_text(encoding="utf-8")

    kept = 0
    for i, (after, by) in enumerate(plan_variants(end=original.end.frames, count=count,
                                                  step=step), start=1):  # fmt: skip
        variant = work / f"v{i}.jsonl"
        try:
            variant.write_text(varied(text, after=after, by=by), encoding="utf-8")
            new = derived_tape(variant.read_text(encoding="utf-8"),
                               play(variant, work / f"v{i}.played.jsonl"),
                               source=tape_file.name, after=after, by=by)  # fmt: skip
            candidate = work / f"d{i}.jsonl"
            candidate.write_text(new, encoding="utf-8")
            again = parse_tape(play(candidate, work / f"d{i}.again.jsonl"))
        except (*_RUN_ERRORS, TapeError, PerturbError) as error:
            echo(t(Msg.GECKOTCH_FAILED, detail=str(error)))
            return ExitCode.ENVIRONMENT
        if not compare(parse_tape(new), again).same:
            echo(t(Msg.DERIVE_UNSTEADY, index=i, after=after, by=by))
            continue
        target = tape_file.with_name(f"{tape_file.stem}-d{i}.jsonl")
        target.write_text(new, encoding="utf-8")
        kept += 1
        echo(t(Msg.DERIVE_KEPT, index=i, after=after, by=by, path=str(target)))
    echo(t(Msg.DERIVE_DONE, kept=kept, count=count))
    return ExitCode.OK
