"""``nightplay classify`` and ``nightplay answer`` (G6, ADR-0019).

classify: bug / spec gap / intended for one observation, a repro file, or a file of
cases with the expected answers (the evaluation). answer: append a person's answer to
a spec question to nightplay/decisions.md, which classify reads from then on.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, ConfigDict, ValidationError
from ruamel.yaml import YAML

from adapters.clock_system import SystemClock
from apps.cli.godot_project import GodotProject, ProjectError, load_godot_project
from apps.cli.run import ExitCode
from core.classify import Classification, Label, SpecSource, classify
from core.explore import ReproError, load
from core.i18n import Msg, t
from core.ports import ClockPort, LLMPort
from core.schema import DefinitionError

DECISIONS_FILE = "decisions.md"
MAX_QUOTES = 3
_LABELS = {
    Label.BUG: Msg.CLASSIFY_BUG,
    Label.SPEC_GAP: Msg.CLASSIFY_SPEC_GAP,
    Label.INTENDED: Msg.CLASSIFY_INTENDED,
    Label.NEEDS_REVIEW: Msg.CLASSIFY_NEEDS_REVIEW,
}


@dataclass(frozen=True)
class ClassifyOptions:
    project: Path
    observation: str | None = None
    repro: Path | None = None
    cases: Path | None = None


class _Case(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    expected: Label
    observation: str


def execute_classify(
    options: ClassifyOptions,
    *,
    echo: Callable[[str], None],
    llm: LLMPort | None = None,
    clock: ClockPort | None = None,
    environ: Mapping[str, str] = os.environ,
) -> int:
    loaded = _setup(options.project, environ, echo)
    if loaded is None:
        return ExitCode.DEFINITION
    _project, model, sources = loaded
    port = llm if llm is not None else _anthropic()
    if options.cases is not None:
        return _cases(options.cases, sources, port, model, echo, clock or SystemClock())
    observation = options.observation
    if options.repro is not None:
        try:
            observation = observation_of_repro(options.repro)
        except (OSError, ReproError) as error:
            echo(t(Msg.REPLAY_BAD_FILE, path=str(options.repro), detail=str(error)))
            return ExitCode.DEFINITION
    if not observation:
        echo(t(Msg.CLASSIFY_NEED_INPUT))
        return ExitCode.DEFINITION
    result = classify(observation, sources, port, model)
    for line in describe(result):
        echo(line)
    return ExitCode.OK if result.label is not Label.NEEDS_REVIEW else ExitCode.FAILED


def execute_answer(
    project_dir: Path,
    question: str,
    answer: str,
    *,
    echo: Callable[[str], None],
    clock: ClockPort | None = None,
    environ: Mapping[str, str] = os.environ,
) -> int:
    try:
        project = load_godot_project(project_dir, environ)
    except (ProjectError, DefinitionError) as error:
        echo(str(error))
        return ExitCode.DEFINITION
    path = project.glue / DECISIONS_FILE
    date = (clock or SystemClock()).now().astimezone().strftime("%Y-%m-%d")
    head = "" if path.is_file() else t(Msg.CLASSIFY_DECISIONS_HEAD) + "\n"
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(f"{head}\n## {date} {question.strip()}\n\n{answer.strip()}\n")
    echo(t(Msg.CLASSIFY_ANSWER_SAVED, path=str(path)))
    return ExitCode.OK


def describe(result: Classification) -> list[str]:
    lines = [t(Msg.CLASSIFY_RESULT, label=t(_LABELS[result.label]), reason=result.reason or "-")]
    for quote in result.quotes[:MAX_QUOTES]:
        lines.append(t(Msg.CLASSIFY_QUOTE, source=quote.source, text=quote.text.strip()[:160]))
    if result.label is Label.SPEC_GAP:
        lines.append(t(Msg.CLASSIFY_QUESTION, question=result.question))
    for problem in result.problems:
        lines.append(t(Msg.CLASSIFY_PROBLEM, problem=problem[:200]))
    return lines


def observation_of_repro(path: Path) -> str:
    repro = load(path.read_text(encoding="utf-8"))
    finding = repro.finding
    moves = ", ".join(f"{m.frame}:{m.action}x{m.length}" for m in repro.moves)
    return (
        f"Watcher: {finding.watcher.value}\nRule or log line: {finding.name}\n"
        f"Scene: {finding.scene}\nFrame: {finding.frame}\nMessage: {finding.message}\n"
        f"Start: {repro.start_name}\nMoves (frame:action x frames): {moves}"
    )


def load_sources(project: GodotProject, paths: list[str]) -> list[SpecSource]:
    sources = []
    for relative in [*paths, DECISIONS_FILE]:
        file = (project.glue / relative).resolve()
        if file.is_file():
            name = relative if relative == DECISIONS_FILE else _name(project, file)
            sources.append(SpecSource(name, file.read_text(encoding="utf-8")))
    return sources


def _name(project: GodotProject, file: Path) -> str:
    try:
        return file.relative_to(project.glue.parent).as_posix()
    except ValueError:
        return file.name


def _setup(
    folder: Path, environ: Mapping[str, str], echo: Callable[[str], None]
) -> tuple[GodotProject, str, list[SpecSource]] | None:
    try:
        project = load_godot_project(folder, environ)
    except (ProjectError, DefinitionError) as error:
        echo(str(error))
        return None
    settings = project.settings.classify
    if settings is None:
        echo(t(Msg.CLASSIFY_NO_SETTINGS, path=str(project.glue / "nightplay.yaml")))
        return None
    return project, settings.model, load_sources(project, list(settings.sources))


def _cases(
    path: Path,
    sources: list[SpecSource],
    llm: LLMPort,
    model: str,
    echo: Callable[[str], None],
    clock: ClockPort,
) -> int:
    try:
        raw = YAML(typ="safe").load(path.read_text(encoding="utf-8"))
        cases = [_Case.model_validate(item) for item in raw]
    except (OSError, ValidationError, TypeError) as error:
        echo(t(Msg.REPLAY_BAD_FILE, path=str(path), detail=str(error)))
        return ExitCode.DEFINITION
    rows, right, decided_gap = [], 0, 0
    for case in cases:
        result = classify(case.observation, sources, llm, model)
        ok = result.label is case.expected
        right += ok
        if case.expected is Label.SPEC_GAP and result.label in (Label.BUG, Label.INTENDED):
            decided_gap += 1
        rows.append((case, result, ok))
        if not ok:
            echo(
                t(
                    Msg.CLASSIFY_CASE_WRONG,
                    case=case.id,
                    expected=t(_LABELS[case.expected]),
                    got=t(_LABELS[result.label]),
                )
            )
    report = _write_report(path, rows, model, clock)
    echo(
        t(
            Msg.CLASSIFY_CASES_SUMMARY,
            right=right,
            total=len(cases),
            decided=decided_gap,
            path=str(report),
        )
    )
    return ExitCode.OK if right == len(cases) else ExitCode.FAILED


def _write_report(
    cases_file: Path,
    rows: list[tuple[_Case, Classification, bool]],
    model: str,
    clock: ClockPort,
) -> Path:
    folder = cases_file.parent / "results"
    folder.mkdir(parents=True, exist_ok=True)
    stamp = clock.now().astimezone().strftime("%Y%m%d-%H%M%S")
    lines = [
        t(Msg.CLASSIFY_RESULTS_TITLE, stamp=stamp, model=model),
        "",
        t(Msg.CLASSIFY_RESULTS_HEAD),
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for case, result, ok in rows:
        quote = result.quotes[0].text.strip()[:80].replace("|", "/") if result.quotes else ""
        note = (result.question or "; ".join(result.problems))[:120].replace("|", "/")
        lines.append(
            f"| {case.id} | {case.expected.value} | {result.label.value} | "
            f"{'○' if ok else '×'} | {quote} | {note} |"
        )
    path = folder / f"{stamp}.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return path


def _anthropic() -> LLMPort:
    from adapters.llm_anthropic import AnthropicLLM

    return AnthropicLLM()
