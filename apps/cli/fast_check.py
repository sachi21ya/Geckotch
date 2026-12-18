"""``nightplay fast-check`` (ADR-0134): may this game's AI tests run sped up?

The game's tests (``nightplay/ai_tests``, as observe uses them) at one commit, in a private
clone as observe takes it: twice at normal speed, then 2 or more times sped up (4 by default),
one run after the other (a busy PC changed what was observed, 2876). Each run's OBSERVE lines
less the game's wavering keys (observe's ``unsteady.txt``) are compared by their sha1. Only when
every sped-up run shows the normal runs' values does it recommend ``fast: true``; otherwise it
says to leave it off, naming the values that differed (the first 5, the rest counted) for the
tester to read: none is left out by itself. The words go to the output and, as a row, to the
page's list of checks (observe's results folder, apps/ui/observe_rows.py). Nothing is written to
nightplay.yaml.
"""

from __future__ import annotations

import contextlib
import json
import shutil
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from adapters.device_godot import import_resources
from adapters.tests_ai import GodotAiTests
from adapters.vcs_git import GitWorktrees, PrivateClone
from apps.cli.godot_project import ProjectError, load_godot_project
from apps.cli.made_tests import made_by_writer, outside_files
from apps.cli.observe_quick import FOLDER, RUN_FILE, RUN_LIMIT_S, TESTS, Importer
from apps.cli.page_lock import held
from apps.cli.run import ExitCode
from apps.cli.twin_quick import default_place
from core.i18n import Msg, t
from core.observe.speed import (
    FAST_ARGS,
    FAST_RUNS,
    MIN_FAST_RUNS,
    NORMAL_RUNS,
    UNSTEADY,
    FastVerdict,
    decide,
    differing,
    differing_keys,
    line_sha,
    observed_lines,
)
from core.ports import AiTestsPort, MeasureLockPort, WorkspaceError
from core.schema import DefinitionError

BRANCH = "nightplay-obs-fast"
RUNS = "fast-check-runs"
LOCK_STATE = "fast-check"  # page_lock's files beside it: whom it waits for, how long it held
SHOWN = 5  # names of differing values shown; the rest counted (PM 12/03)
EXIT = {FastVerdict.SAME: ExitCode.OK, FastVerdict.DIFFERS: ExitCode.FAILED,
        FastVerdict.WAVERS: ExitCode.FAILED, FastVerdict.NO_LOG: ExitCode.ENVIRONMENT}  # fmt: skip


@dataclass(frozen=True)
class FastCheckOptions:
    project: Path  # the folder with nightplay/nightplay.yaml
    ref: str = "HEAD"
    fast_runs: int = FAST_RUNS
    work: Path | None = None


def execute_fast_check(
    options: FastCheckOptions,
    *,
    echo: Callable[[str], None],
    environ: Mapping[str, str],
    tests: Callable[[Path, Sequence[str]], AiTestsPort] | None = None,
    importer: Importer | None = None,
    lock: MeasureLockPort | None = None,
) -> int:
    if options.fast_runs < MIN_FAST_RUNS:
        echo(t(Msg.FAST_CHECK_TOO_FEW))
        return ExitCode.DEFINITION
    try:
        project = load_godot_project(options.project.resolve(), environ)
    except (ProjectError, DefinitionError) as error:
        echo(str(error))
        return ExitCode.DEFINITION
    written = project.game / TESTS
    if not (written / RUN_FILE).is_file():
        echo(t(Msg.OBSERVE_QUICK_NO_TESTS, path=str(written / RUN_FILE)))
        return ExitCode.DEFINITION
    outside = [] if made_by_writer(written) else outside_files(written)
    if outside:  # the gate's paths check, as observe does for an agent's tests
        echo(t(Msg.OBSERVE_QUICK_TESTS_OUTSIDE, files=", ".join(outside[:5])))
        return ExitCode.DEFINITION
    try:
        top = PrivateClone.toplevel(project.game)
    except WorkspaceError:
        echo(t(Msg.TWIN_QUICK_NOT_GIT, path=str(project.game)))
        return ExitCode.DEFINITION
    place = (options.work or default_place(top, environ)).resolve() / FOLDER
    clone = PrivateClone(top, place / "repo")
    try:
        clone.pin(BRANCH, clone.resolve(options.ref))
    except WorkspaceError:
        echo(t(Msg.TWIN_QUICK_BAD_REF, ref=options.ref, path=str(top)))
        return ExitCode.DEFINITION
    folder = GitWorktrees(clone.place, place / "worktrees").prepare(BRANCH, BRANCH).path
    folder = folder / project.game.resolve().relative_to(top)
    shutil.rmtree(folder / TESTS, ignore_errors=True)
    (folder / TESTS).parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(written, folder / TESTS)
    runs = place / RUNS
    shutil.rmtree(runs, ignore_errors=True)
    echo(t(Msg.OBSERVE_QUICK_IMPORT, ref=options.ref))
    (importer or import_resources)(
        project.executable, folder, runs / "import.log", user_dir=runs / "import"
    )
    wavering = _listed(place / UNSTEADY)
    make = tests or (lambda executable, args: GodotAiTests(executable, environ, args))
    shas: dict[str, list[str | None]] = {"normal": [], "fast": []}
    seen: dict[str, list[list[str] | None]] = {"normal": [], "fast": []}
    lines: list[str] = []
    owner = f"nightplay fast-check ({project.game.name})"
    with held(place / LOCK_STATE, owner, lock):  # this PC's measuring lock, when it has one
        for speed, args, count in (("normal", (), NORMAL_RUNS),
                                   ("fast", FAST_ARGS, options.fast_runs)):  # fmt: skip
            runner = make(project.executable, args)
            words = t(Msg.FAST_CHECK_NORMAL if speed == "normal" else Msg.FAST_CHECK_FAST)
            for index in range(1, count + 1):
                echo(t(Msg.FAST_CHECK_RUN, ref=options.ref, speed=words, index=index,
                       count=count))  # fmt: skip
                log = runs / f"{speed}-{index}.log"
                runner.run(folder, log, timeout_s=RUN_LIMIT_S)
                observed = _observed(log, wavering)
                seen[speed].append(observed)
                shas[speed].append(None if observed is None else line_sha(observed))
                lines.append(_line(words, index, observed))
    verdict = decide(shas["normal"], shas["fast"])
    said = [_words(verdict, shas)]
    names = _names(seen) if verdict is FastVerdict.DIFFERS else []
    if names:  # which values, for the tester to read and decide (PM 12/03): none left out
        said.append(differing_words(names))
    for line in said:
        echo(line)
    _write(place / "results", options, verdict, said, shas, lines, names, len(wavering), echo)
    return EXIT[verdict]


def differing_words(names: list[str]) -> str:
    shown = t(Msg.REPORT_LIST_SEP).join(names[:SHOWN])
    if len(names) > SHOWN:
        shown += t(Msg.REPORT_LIST_SEP) + t(Msg.FAST_CHECK_MORE, count=len(names) - SHOWN)
    return t(Msg.FAST_CHECK_DIFFERING, count=len(names), names=shown)


def _names(seen: dict[str, list[list[str] | None]]) -> list[str]:
    """The keys any sped-up run showed otherwise than the normal runs (which are alike)."""
    normal = seen["normal"][0] or []
    names: dict[str, None] = {}
    for run in seen["fast"]:
        names |= dict.fromkeys(differing_keys(normal, run or []))
    return list(names)


def _listed(file: Path) -> set[str]:
    with contextlib.suppress(OSError):
        text = file.read_text(encoding="utf-8")
        return {x.split("\t")[0].strip() for x in text.splitlines() if x.strip()}
    return set()


def _observed(log: Path, wavering: set[str]) -> list[str] | None:
    if not log.is_file():
        return None
    return observed_lines(log.read_text(encoding="utf-8", errors="replace"), wavering)


def _line(speed: str, index: int, observed: list[str] | None) -> str:
    if observed is None:
        return t(Msg.FAST_CHECK_NO_LOG_LINE, speed=speed, index=index)
    return t(Msg.FAST_CHECK_RUN_LINE, speed=speed, index=index, lines=len(observed),
             sha=line_sha(observed))  # fmt: skip


def _words(verdict: FastVerdict, shas: dict[str, list[str | None]]) -> str:
    fast = len(shas["fast"])
    if verdict is FastVerdict.SAME:
        return t(Msg.FAST_CHECK_SAME, fast=fast)
    if verdict is FastVerdict.DIFFERS:
        return t(Msg.FAST_CHECK_DIFFERS, fast=fast, differ=differing(shas["normal"], shas["fast"]))
    return t(Msg.FAST_CHECK_WAVERS if verdict is FastVerdict.WAVERS else Msg.FAST_CHECK_NO_LOG)


def _write(
    results: Path,
    options: FastCheckOptions,
    verdict: FastVerdict,
    said: list[str],
    shas: dict[str, list[str | None]],
    lines: list[str],
    names: list[str],
    left_out: int,
    echo: Callable[[str], None],
) -> None:
    """A row of the page's list (found: false, the verdict in words) and its report."""
    now = datetime.now()
    result = {
        "kind": "fast-check", "found": False, "same": verdict is FastVerdict.SAME,
        "decision": verdict.value, "verdict": said[0], "ref": options.ref,
        "base": t(Msg.FAST_CHECK_ROW_BASE, ref=options.ref, count=len(shas["normal"])),
        "head": t(Msg.FAST_CHECK_ROW_HEAD, ref=options.ref, count=len(shas["fast"])),
        "normal": shas["normal"], "fast": shas["fast"], "left_out": left_out,
        "differing": len(names), "differing_shown": names[:SHOWN],
    }  # fmt: skip
    report = [t(Msg.FAST_CHECK_TITLE, ref=options.ref), "", *(f"- {x}" for x in said),
              "- " + t(Msg.FAST_CHECK_LEFT_OUT, count=left_out),
              *(f"- {x}" for x in lines)]  # fmt: skip
    table = results / f"{now:%Y%m%d-%H%M%S}.md"
    results.mkdir(parents=True, exist_ok=True)
    table.write_text("\n".join(report) + "\n", encoding="utf-8", newline="\n")
    table.with_suffix(".json").write_text(
        json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n"
    )
    echo(t(Msg.EVAL_SAVED, path=str(table)))
