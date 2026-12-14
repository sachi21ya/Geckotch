"""Two commits of the person's game, with the AI tests an agent wrote run on both (ADR-0066).

The agent writes expectation-free tests into ``nightplay/ai_tests/`` beside project.godot
(they print values with np_observe.gd, ADR-0059). This takes the two commits into a private clone of
NightPlay's own (as ``twin --base`` does, ADR-0050), copies the working ``nightplay/ai_tests/`` into
both, imports each, runs the base 3 times and the head 2 times, and judges the head's runs
against the base's (``observe_result``). The report is a short table in Japanese.

The game's keys that ever wavered in a base are kept in ``observe/unsteady.txt`` and left out
(ADR-0115). With nightplay.yaml's ``fast: true`` every run is sped up and the list is a sped-up
one of its own, begun from the normal one (ADR-0134). With ``triage``, a find is put to triage
as v6 did (ADR-0121): each request to a fresh ``claude -p`` (sonnet-5-5), the answers kept in
``observe/triage-cache/``.
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Protocol

from adapters.device_godot import import_resources
from adapters.llm_claude_cli import ClaudeCliAsk
from adapters.tests_ai import GodotAiTests
from adapters.vcs_git import GitWorktrees, PrivateClone
from apps.cli.godot_project import ProjectError, load_godot_project
from apps.cli.made_tests import made_by_writer, outside_files
from apps.cli.observe import ObserveOptions, observe_result
from apps.cli.observe_ask import ask_folder
from apps.cli.observe_unsteady import add_wavering
from apps.cli.run import ExitCode
from apps.cli.twin_quick import default_place
from core.i18n import Msg, t
from core.observe.speed import FAST_ARGS, unsteady_name
from core.observe.triage import TRIAGE_MODEL
from core.ports import AiTestsPort, WorkspaceError
from core.ports_ask import AskPort
from core.schema import DefinitionError

TESTS = "nightplay/ai_tests"  # inside nightplay/: the only folder NightPlay may add to a game (G4)
RUN_FILE = "run.gd"
FOLDER = "observe"
BASE_BRANCH = "nightplay-obs-base"
HEAD_BRANCH = "nightplay-obs-head"
BASE_RUNS = 3  # values that differ between these are left out (ADR-0059)
HEAD_RUNS = 2  # changed only when both runs show it (ADR-0060)
RUN_LIMIT_S = 330.0  # the writer is told 5 minutes; a little more before it counts as stopped
SHOWN = 5
TRIAGE = "triage"  # one folder of requests and answers a check
TRIAGE_CACHE = "triage-cache"  # answers kept by what was asked
# v6's request (notes r6/triage/prompt.md, sha1 e24fba6b), as it was
TRIAGE_TEMPLATE = Path(__file__).parent / "templates" / "triage-prompt.md"
# what v6 told the model with no tools: print the JSON the request says to write
TRIAGE_NOTE = Path(__file__).parent / "templates" / "triage-note.txt"


class Importer(Protocol):
    def __call__(
        self, executable: Path, game_dir: Path, log_file: Path, *, user_dir: Path
    ) -> None: ...


@dataclass(frozen=True)
class ObserveQuickOptions:
    project: Path  # the folder with nightplay/nightplay.yaml
    base: str = "HEAD~1"
    head: str = "HEAD"
    work: Path | None = None
    # A find put to triage as v6 did (ADR-0121): a fresh claude -p per request, one model
    triage: bool = False


def execute_observe_quick(
    options: ObserveQuickOptions,
    *,
    echo: Callable[[str], None],
    environ: Mapping[str, str],
    tests: Callable[[Path, Sequence[str]], AiTestsPort] | None = None,
    importer: Importer | None = None,
    asker: Callable[[str], AskPort] | None = None,
) -> int:
    """``tests``: the runner for Godot and its run args (the sped-up ones, ADR-0134)."""
    try:
        project = load_godot_project(options.project.resolve(), environ)
    except (ProjectError, DefinitionError) as error:
        echo(str(error))
        return ExitCode.DEFINITION
    written = project.game / TESTS
    if not (written / RUN_FILE).is_file():
        echo(t(Msg.OBSERVE_QUICK_NO_TESTS, path=str(written / RUN_FILE)))
        return ExitCode.DEFINITION
    v6_tests = made_by_writer(written)  # made by v6's writer and gate, as they were (ADR-0121)
    if not v6_tests:  # an agent's tests: the gate's paths check, and v6's numbers do not hold
        outside = outside_files(written)
        if outside:
            echo(t(Msg.OBSERVE_QUICK_TESTS_OUTSIDE, files=", ".join(outside[:5])))
            return ExitCode.DEFINITION
        echo(t(Msg.OBSERVE_QUICK_NOT_V6_TESTS))
    try:
        top = PrivateClone.toplevel(project.game)
    except WorkspaceError:
        echo(t(Msg.TWIN_QUICK_NOT_GIT, path=str(project.game)))
        return ExitCode.DEFINITION
    place = (options.work or default_place(top, environ)).resolve() / FOLDER
    clone = PrivateClone(top, place / "repo")
    commits: dict[str, str] = {}
    for name, ref in ((BASE_BRANCH, options.base), (HEAD_BRANCH, options.head)):
        try:
            commits[name] = clone.resolve(ref)
        except WorkspaceError:
            echo(t(Msg.TWIN_QUICK_BAD_REF, ref=ref, path=str(top)))
            return ExitCode.DEFINITION
    try:
        for name, commit in commits.items():
            clone.pin(name, commit)
    except WorkspaceError as error:
        echo(t(Msg.EVAL_BASE_FAILED, detail=str(error)))
        return ExitCode.ENVIRONMENT
    inside = project.game.resolve().relative_to(top)
    worktrees = GitWorktrees(clone.place, place / "worktrees")
    fast = project.settings.fast  # ADR-0134
    if fast:
        echo(t(Msg.OBSERVE_QUICK_FAST))
    make_runner = tests or (lambda executable, args: GodotAiTests(executable, environ, args))
    runner = make_runner(project.executable, FAST_ARGS if fast else ())
    load = importer or import_resources
    runs = place / "runs"
    shutil.rmtree(runs, ignore_errors=True)
    logs: dict[str, list[Path]] = {}
    for name, ref, count in (
        (BASE_BRANCH, options.base, BASE_RUNS),
        (HEAD_BRANCH, options.head, HEAD_RUNS),
    ):
        folder = worktrees.prepare(name, name).path / inside
        shutil.rmtree(folder / TESTS, ignore_errors=True)
        (folder / TESTS).parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(written, folder / TESTS)
        echo(t(Msg.OBSERVE_QUICK_IMPORT, ref=ref))
        load(project.executable, folder, runs / f"import-{name}.log", user_dir=runs / "import")
        logs[name] = []
        for index in range(1, count + 1):
            echo(t(Msg.OBSERVE_QUICK_RUN, ref=ref, index=index, count=count))
            log = runs / f"{name}-{index}.log"
            runner.run(folder, log, timeout_s=RUN_LIMIT_S)
            logs[name].append(log)
    listed = place / unsteady_name(fast=fast)  # a sped-up base's keys stay apart (ADR-0134)
    normal = place / unsteady_name(fast=False)
    if fast and not listed.exists() and normal.is_file():  # starts from what wavered unsped
        shutil.copyfile(normal, listed)
    add_wavering(listed, logs[BASE_BRANCH])
    now = datetime.now()
    asked = (asker or _claude)(TRIAGE_MODEL)
    judged = ObserveOptions(
        tuple(logs[BASE_BRANCH]),
        tuple(logs[HEAD_BRANCH]),
        repo=clone.place,
        base_ref=BASE_BRANCH,
        branch_ref=HEAD_BRANCH,
        triage_dir=place / TRIAGE / f"{now:%Y%m%d-%H%M%S-%f}" if options.triage else None,
        triage_template=TRIAGE_TEMPLATE if options.triage else None,
        tests_dir=written,
        unsteady_list=listed,
    )
    result = {**_judged(judged, asked, place / TRIAGE_CACHE, echo), "triage_asked": options.triage}
    # for the page's list (ADR-0121): which commits, and the verdict in words
    result |= {"base": options.base, "head": options.head, "verdict": verdict(result, options.base)}
    result["v6_tests"] = v6_tests
    result["fast"] = fast
    table = place / "results" / f"{now:%Y%m%d-%H%M%S}.md"
    table.parent.mkdir(parents=True, exist_ok=True)
    table.write_text(render(result, options.base, options.head), encoding="utf-8", newline="\n")
    (table.with_suffix(".json")).write_text(
        json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    echo(t(Msg.EVAL_SAVED, path=str(table)))
    return ExitCode.OK


def _claude(model: str) -> AskPort:
    return ClaudeCliAsk(model=model, note=TRIAGE_NOTE.read_text(encoding="utf-8").strip())


def _judged(
    options: ObserveOptions, ask: AskPort, cache: Path, echo: Callable[[str], None]
) -> dict[str, object]:
    """observe's judgement; a find's triage requests asked, then judged again with the answers."""
    result = observe_result(options)
    if options.triage_dir is None or result["triage"] is None:
        return result
    done = ask_folder(options.triage_dir, ask, cache=cache, model=TRIAGE_MODEL)
    if done.error is not None:
        echo(t(Msg.OBSERVE_QUICK_CANNOT_ASK, detail=str(done.error)))
    return observe_result(options)


def verdict(result: Mapping[str, object], base: str) -> str:
    if not result["base_ran"]:
        return t(Msg.OBSERVE_QUICK_BASE_DID_NOT_RUN, base=base)
    if result["found"]:
        return t(Msg.OBSERVE_QUICK_CHANGED)
    if result.get("found_before_triage"):
        return t(Msg.OBSERVE_QUICK_TRIAGE_DROPPED)
    return t(Msg.OBSERVE_QUICK_SAME)


def render(result: Mapping[str, object], base: str, head: str) -> str:
    """The judgement as a short report: the verdict, then what the head's runs showed."""
    lines = [t(Msg.OBSERVE_QUICK_TITLE, base=base, head=head), ""]
    lines.append(f"- {verdict(result, base)}")
    if result["found"] and result.get("triage"):
        lines.append("- " + t(Msg.OBSERVE_QUICK_TRIAGE_KEPT))
    if not result.get("triage_asked"):
        lines.append("- " + t(Msg.OBSERVE_QUICK_TRIAGE_OFF))
    if result.get("v6_tests") is False:
        lines.append("- " + t(Msg.OBSERVE_QUICK_NOT_V6_TESTS))
    if result.get("fast"):
        lines.append("- " + t(Msg.OBSERVE_QUICK_FAST))
    lines.append(
        "- " + t(Msg.OBSERVE_QUICK_BASE, steady=result["steady"], unsteady=result["unsteady"])
    )
    runs = result["runs"]
    assert isinstance(runs, list)
    for index, run in enumerate(runs, start=1):
        lines.append(
            "- "
            + t(
                Msg.OBSERVE_QUICK_HEAD_RUN,
                head=head,
                index=index,
                differences=run["differences"],
                explained=run["explained"],
                failed=", ".join(run["failed"]) or "-",
                ran=t(Msg.OBSERVE_QUICK_NOT_RUN) if run["not_run"] else "",
            )
        )
    shown = runs[0]["shown"] if runs else []
    if shown:
        lines += ["", t(Msg.OBSERVE_QUICK_SHOWN, count=min(len(shown), SHOWN))]
        for key, before, after in shown[:SHOWN]:
            lines.append(
                "- " + t(Msg.REPORT_LABELLED, label=f"`{key}`", text=f"{before} → {after}")
            )
    return "\n".join(lines) + "\n"
