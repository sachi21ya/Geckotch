"""The replay check: the second check behind the page's one button (PM 11/27).

After the twin, every recorded play in the game's ``nightplay\\tapes\\`` is played to its end
(``geckotch enter --replay-only``, ADR-0086) on the twin's two version copies: the old one 3
times, then the new one 2 times, side by side on a hidden desktop (ADR-0087). Each run's
replayed tape is compared with the recording, and one verdict per tape (core/replay/check.py)
is written beside the twin's result as ``<results>/replay/<stamp>.json`` for the page.

No tapes: nothing is played, an empty report is written and the person is told how to record
one. A tape the old version cannot follow is stale and the new version is not played.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from adapters.vcs_git import PrivateClone
from apps.cli.geckotch_enter import EnterOptions, execute_enter
from apps.cli.godot_project import GLUE_FOLDER
from apps.cli.run import ExitCode
from apps.cli.twin_quick import BASE_BRANCH, HEAD_BRANCH, default_place
from core.i18n import Msg, t
from core.replay.check import (
    ReplayReadError,
    ReplayReport,
    RunSeen,
    TapeState,
    TapeVerdict,
    judge_tape,
    parse_report,
)
from core.tape.model import Tape, TapeError, compare, parse_tape
from core.ui.checks import CheckReadError, parse_check

TAPES = "tapes"  # where ``geckotch record`` writes (geckotch.py TAPES_FOLDER)
REPLAY = "replay"  # beside the twin's results
BASE_RUNS = 3  # as the measurer ran it (geckotch/replay/PLAN.md)
HEAD_RUNS = 2
PARALLEL = 3  # three at once on a hidden desktop matched 3/3 (ADR-0087 addendum)
SAID = {
    TapeState.SAME: Msg.REPLAY_SAME,
    TapeState.DIVERGED: Msg.REPLAY_DIVERGED,
    TapeState.STALE: Msg.REPLAY_STALE,
    TapeState.FAILED: Msg.REPLAY_FAILED,
}

Enter = Callable[..., int]  # execute_enter's shape: (options, *, echo) -> exit code


@dataclass(frozen=True)
class ReplayOptions:
    game: Path  # the folder of project.godot in the person's repository (its tapes)
    versions: Path  # the twin's worktrees folder (nightplay-base, nightplay-head)
    relative: Path  # the game's folder inside the repository
    results: Path  # the twin's results folder
    stamp: str  # the twin's result this report belongs to
    base: str  # short commits, for the page
    head: str
    out: Path  # where the runs' logs and replayed tapes go
    desktop: str = ""  # a hidden desktop's name ("" for the person's screen: one at a time)


def report_file(results: Path, stamp: str) -> Path:
    return results / REPLAY / f"{stamp}.json"


def tapes_of(game: Path) -> list[Path]:
    """The recorded plays: not the replays written beside them (``<tape>.replay-*``), not the
    ones set aside in ``rejected``."""
    found = (game / GLUE_FOLDER / TAPES).glob("*.jsonl")
    return sorted(p for p in found if ".replay-" not in p.name)


def execute_replay_check(
    options: ReplayOptions, *, enter: Enter = execute_enter, echo: Callable[[str], None]
) -> int:
    tapes = tapes_of(options.game)
    if tapes:
        echo(t(Msg.REPLAY_START, count=len(tapes), base=BASE_RUNS, head=HEAD_RUNS))
    else:
        echo(t(Msg.REPLAY_NO_TAPES))
    verdicts = tuple(_one(options, tape, enter, echo) for tape in tapes)
    report = ReplayReport(options.stamp, options.base, options.head, verdicts)
    file = report_file(options.results, options.stamp)
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(report.to_text(), encoding="utf-8")
    echo(t(Msg.REPLAY_WROTE, path=str(file)))
    return ExitCode.OK


def _one(
    options: ReplayOptions, tape: Path, enter: Enter, echo: Callable[[str], None]
) -> TapeVerdict:
    out = options.out / tape.stem
    try:
        original = parse_tape(tape.read_text(encoding="utf-8"))
    except (OSError, TapeError) as error:
        echo(t(Msg.REPLAY_BAD_TAPE, tape=tape.name, detail=str(error)))
        return judge_tape(tape.name, [None], [])
    base = _runs(options, tape, original, out, "base", BASE_BRANCH, BASE_RUNS, enter, echo)
    stale = any(run is not None and run.diverged_at is not None for run in base)
    head = [] if stale or None in base else _runs(options, tape, original, out, "head",
                                                   HEAD_BRANCH, HEAD_RUNS, enter, echo)  # fmt: skip
    verdict = judge_tape(tape.name, base, head)
    echo(t(SAID[verdict.state], tape=tape.name, frame=verdict.frame,
           keys=", ".join(verdict.keys)))  # fmt: skip
    return verdict


def _runs(
    options: ReplayOptions,
    tape: Path,
    original: Tape,
    out: Path,
    name: str,
    branch: str,
    runs: int,
    enter: Enter,
    echo: Callable[[str], None],
) -> list[RunSeen | None]:
    asked = EnterOptions(tape=tape, frame=0, tests=Path(), out=out, name=name,
                         project=options.versions / branch / options.relative, runs=runs,
                         replay_only=True, desktop=options.desktop,
                         parallel=PARALLEL if options.desktop else 1)  # fmt: skip
    if enter(asked, echo=echo) != ExitCode.OK:
        return [None]
    return [_seen(original, out / f"{name}-{i}.tape.jsonl") for i in range(1, runs + 1)]


def _seen(original: Tape, replayed: Path) -> RunSeen | None:
    try:
        agreement = compare(original, parse_tape(replayed.read_text(encoding="utf-8")))
    except (OSError, TapeError):
        return None
    if agreement.same:
        return RunSeen(None, (), None)
    return RunSeen(agreement.first_frame, agreement.keys, agreement.reason, agreement.values)


def after_twin(
    game: Path,
    table: Path,
    *,
    environ: Mapping[str, str],
    echo: Callable[[str], None],
    desktop: str = "",
    enter: Enter = execute_enter,
) -> Path | None:
    """The replay check on the copies the twin left (``<place>/worktrees``), its report beside
    the twin's table (``<results>/replay/<stamp>.json``); None when it could not begin."""
    top = PrivateClone.toplevel(game)
    place = default_place(top, environ)
    stamp, results = table.stem, table.parent
    try:
        check = parse_check((results / f"{stamp}.json").read_text(encoding="utf-8"))
        base, head = check.base, check.head
    except (OSError, CheckReadError):
        base = head = ""
    options = ReplayOptions(game=game, versions=place / "worktrees", relative=game.relative_to(top),
                            results=results, stamp=stamp, base=base, head=head,
                            out=place / REPLAY / stamp, desktop=desktop)  # fmt: skip
    execute_replay_check(options, enter=enter, echo=echo)
    file = report_file(results, stamp)
    return file if file.is_file() else None


def summary(text: str) -> list[str]:
    """One line per tape (or the no-tapes line) for the MCP's status; [] when unreadable."""
    try:
        report = parse_report(text)
    except ReplayReadError:
        return []
    if not report.tapes:
        return [t(Msg.REPLAY_NO_TAPES)]
    return [t(SAID[v.state], tape=v.tape, frame=v.frame, keys=", ".join(v.keys))
            for v in report.tapes]  # fmt: skip
