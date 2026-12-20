"""Recording a play from the page (PM 11/27): the tapes the replay check plays.

``record_start`` starts ``python -m apps.cli.record_run <state.json>`` in the background, one
at a time. Like the check, it runs in a private copy of the last commit (the twin's clone,
``<place>\\worktrees\nightplay-record``, the game's nightplay\\ on top and the add-on synced
there): the game's folder gets nothing but the tape in its ``nightplay\tapes``. It opens
the game on the person's screen at the chosen start (geckotch record):
they play, about 3 minutes, without maximising or resizing the window, and close it. The new
tape is then played once on the same version on a hidden desktop (geckotch replay): a tape
that does not follow itself would only ever say "record again" in the replay check, so it is
set aside in ``tapes\\rejected`` at once; one that does is kept. The page reads the end.
"""

from __future__ import annotations

import os
import shutil
import sys
import traceback
from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path

from pydantic import BaseModel, ConfigDict, ValidationError

from adapters.device_godot import sync_addon
from adapters.vcs_git import GitWorktrees, PrivateClone
from apps.cli.geckotch import RecordOptions, execute_record, execute_replay
from apps.cli.godot_project import GLUE_FOLDER
from apps.cli.page_lock import held, waiting_for
from apps.cli.replay_check import TAPES
from apps.cli.run import ExitCode
from apps.cli.twin_quick import WithSettings, default_place
from core.i18n import Msg, t
from core.ports import BackgroundPort, MeasureLockPort
from core.tape.model import TapeError, parse_tape
from core.tape.played import played_frames

HERE = Path(__file__).resolve().parents[2]  # NightPlay's own folder: `-m apps...` runs from it
FOLDER = "record"  # in the game's work place, beside the check's
REJECTED = "rejected"
LIMIT_MIN = 10.0  # a recording longer than this is stopped (the page asks for about 3)
IDLE_S = 120.0  # nothing pressed this long: the window was left open (a trial game 11/27)
COPY = "nightplay-record"  # the copy's name in the twin's clone

Record = Callable[..., int]  # execute_record's shape: (options, *, echo) -> exit code
Replay = Callable[..., int]  # execute_replay's shape


class RecordState(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    project: str  # the game's folder
    start: str  # the start's name in geckotch.yaml
    started_at: str
    log: str
    pid: int | None = None
    code: int | None = None  # None while it runs
    said: str = ""  # the last line for the page


def recording_copy(game: Path, environ: Mapping[str, str] = os.environ) -> Path:
    r"""The game's folder in a private copy of the last commit, nightplay\ on top."""
    top = PrivateClone.toplevel(game)
    place = default_place(top, environ)
    clone = PrivateClone(top, place / "repo")
    commit = clone.resolve("HEAD")
    clone.pin(COPY, commit)
    worktrees = GitWorktrees(clone.place, place / "worktrees", owned=True)
    space = WithSettings(worktrees, game / GLUE_FOLDER, game.relative_to(top)).prepare(COPY, COPY)
    return space.path


def record_and_verify(
    game: Path,
    start: str,
    *,
    record: Record = execute_record,
    replay: Replay = execute_replay,
    copy: Callable[[Path], Path] = recording_copy,
    addon: Callable[[Path], object] = sync_addon,
    now: Callable[[], str] = lambda: f"{datetime.now():%Y%m%d-%H%M%S}",
    echo: Callable[[str], None],
    desktop: str = "",
) -> tuple[int, Path | None]:
    """The exit code and the kept tape (None when none was kept)."""
    work = copy(game)
    addon(work)  # the probe this NightPlay carries, in the copy only
    tape = game / GLUE_FOLDER / TAPES / f"{now()}-{start}-person.jsonl"
    tape.parent.mkdir(parents=True, exist_ok=True)
    code = record(RecordOptions(project=work, start=start, minutes=LIMIT_MIN, out=tape,
                                idle_s=IDLE_S), echo=echo)  # fmt: skip
    if not tape.is_file():
        echo(t(Msg.RECORD_NO_TAPE))
        return ExitCode.FAILED, None
    stopped = _stopped(tape)
    if stopped is not None and stopped[0] == 0:  # nobody played (a trial game 11/27)
        _set_aside(tape)
        echo(t(Msg.RECORD_NO_PLAY, why=stopped[1]))
        return ExitCode.FAILED, None
    why = stopped[1] if stopped is not None else ""
    if code != ExitCode.OK:  # slow frames (a game loading at its start): its replay decides
        echo(t(Msg.RECORD_SLOW))
    echo(t(Msg.RECORD_CHECKING, tape=tape.name))
    followed = replay(tape, echo=echo, project_dir=work, repeat=1, desktop=desktop)
    if followed != ExitCode.OK:
        _set_aside(tape)
        echo(t(Msg.RECORD_AGAIN))
        return ExitCode.FAILED, None
    for made in tape.parent.glob(f"{tape.stem}.replay-*"):  # its check, not a tape
        made.unlink()
    echo(t(Msg.RECORD_KEPT_STOPPED, tape=tape.name, why=why) if why
         else t(Msg.RECORD_KEPT, tape=tape.name))  # fmt: skip
    return ExitCode.OK, tape


def _stopped(tape: Path) -> tuple[int, str] | None:
    """How many moments of play the tape holds (core/tape/played.py), and why it was
    stopped ("" when the person closed the window); None when it cannot be read (its
    replay decides)."""
    try:
        read = parse_tape(tape.read_text(encoding="utf-8"))
    except (OSError, TapeError):
        return None
    width = read.window.width if read.window is not None else None
    played = played_frames(read.events, read.head.fps, width)
    end = read.end
    if end is None or end.why == "closed":
        return len(played), ""
    last = played[-1] if played else 0
    if end.frames - last >= IDLE_S * read.head.fps:
        return len(played), t(Msg.RECORD_STOP_IDLE, minutes=f"{IDLE_S / 60:g}")
    return len(played), t(Msg.RECORD_STOP_LIMIT, minutes=f"{LIMIT_MIN:g}")


def _set_aside(tape: Path) -> None:
    folder = tape.parent / REJECTED
    folder.mkdir(exist_ok=True)
    for one in [tape, *tape.parent.glob(f"{tape.stem}.replay-*")]:
        shutil.move(str(one), str(folder / one.name))


def state_file(place: Path) -> Path:
    return place / FOLDER / "state.json"


def read_record(place: Path) -> RecordState | None:
    try:
        return RecordState.model_validate_json(state_file(place).read_text(encoding="utf-8"))
    except (OSError, ValidationError):
        return None


def record_running(*, background: BackgroundPort, place: Path) -> bool:
    state = read_record(place)
    return (state is not None and state.code is None and state.pid is not None
            and background.alive(state.pid))  # fmt: skip


def record_status(*, background: BackgroundPort, place: Path) -> str:
    state = read_record(place)
    if state is None:
        return ""
    if record_running(background=background, place=place):
        holder = waiting_for(state_file(place))
        if holder is not None:  # this PC's measuring lock is held by another (rc7)
            return t(Msg.UI_LOCK_WAIT, holder=holder)
        return t(Msg.RECORD_RUNNING, start=state.start)
    if state.code is None:  # gone without its end
        return t(Msg.RECORD_LOST, log=state.log)
    return state.said


def record_start(
    project: str,
    start: str,
    *,
    background: BackgroundPort,
    environ: Mapping[str, str],
    place: Path,
    now: Callable[[], str] = lambda: datetime.now().isoformat(timespec="seconds"),
) -> str:
    if record_running(background=background, place=place):
        return t(Msg.RECORD_BUSY)
    target = state_file(place)
    target.parent.mkdir(parents=True, exist_ok=True)
    log = target.parent / "log.txt"
    log.unlink(missing_ok=True)
    state = RecordState(project=project, start=start, started_at=now(), log=str(log))
    target.write_text(state.model_dump_json(indent=1), encoding="utf-8")
    try:
        pid = background.start([sys.executable, "-m", "apps.cli.record_run", str(target)],
                               log=log, cwd=HERE)  # fmt: skip
    except OSError as error:
        target.unlink(missing_ok=True)
        return t(Msg.GECKOTCH_CHECK_START_FAILED, detail=str(error))
    latest = read_record(place)
    if latest is not None and latest.code is None:
        target.write_text(latest.model_copy(update={"pid": pid}).model_dump_json(indent=1),
                          encoding="utf-8")  # fmt: skip
    return t(Msg.RECORD_STARTED)


def run_record(
    target: Path, *, echo: Callable[[str], None] = print, lock: MeasureLockPort | None = None
) -> int:
    from adapters.host_system import SystemHost
    from adapters.host_system.desktop import HiddenDesktop

    state = RecordState.model_validate_json(target.read_text(encoding="utf-8"))
    said: list[str] = []

    def say(line: str) -> None:
        said.append(line)
        echo(line)

    try:
        # A drawn game whose window is not in front falls behind real time (ADR-0039).
        owner = f"geckotch recording from the page ({Path(state.project).name})"
        with held(target, owner, lock), SystemHost().unthrottled(), HiddenDesktop() as desktop:
            code, _ = record_and_verify(Path(state.project), state.start, echo=say,
                                        desktop=desktop)  # fmt: skip
    except Exception:  # the end must be written whatever broke
        say(traceback.format_exc())
        code = int(ExitCode.ENVIRONMENT)
    latest = RecordState.model_validate_json(target.read_text(encoding="utf-8"))
    done = latest.model_copy(update={"code": code, "said": said[-1] if said else ""})
    target.write_text(done.model_dump_json(indent=1), encoding="utf-8")
    return code


def main() -> None:
    from apps.language import use_language

    use_language(os.environ)
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    from adapters.host_system.measure_lock import lock_from_env

    sys.exit(run_record(Path(sys.argv[1]), lock=lock_from_env(os.environ)))


if __name__ == "__main__":
    os.environ.setdefault("PYTHONUTF8", "1")
    main()
