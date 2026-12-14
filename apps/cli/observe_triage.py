"""The triage of one find of ``nightplay observe-judge`` (ADR-0061).

For a found branch, two requests are written into the triage folder under the find's
neutral number (``<number>-1.md``, ``<number>-2.md``); each asks for its answer in
``<number>-<i>.json`` there. A request already written is left as it is. The answers there
are read and checked; the find is dropped when both say the difference is what the change
meant. Asking the model is done outside (a fresh agent per request).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from core.model.external import FileChange
from core.observe import ObservedVerdict
from core.observe.triage import (
    ASKED,
    TriageAnswer,
    dropped,
    naming_tests,
    number,
    read_answer,
    render_diff,
    render_request,
    shared,
)

DIFF_LIMIT = 80_000
TESTS_SHOWN = 3
TEST_LIMIT = 20_000
LEFT_OUT = ("np_observe.gd",)  # NightPlay's helper: in every game, says nothing of one


@dataclass(frozen=True)
class TriageInput:
    folder: Path
    template: Path
    tests: Path | None
    branch: str


def triage(
    given: TriageInput, verdicts: Sequence[ObservedVerdict], files: Sequence[FileChange]
) -> dict[str, object]:
    name = number(given.branch)
    differences, failed = shared(verdicts)
    template = given.template.read_text(encoding="utf-8")
    sources = _sources(given.tests)
    chosen = naming_tests([d.key for d in differences], failed, sources)[:TESTS_SHOWN]
    tests = [(path, sources[path][:TEST_LIMIT]) for path in chosen]
    diff = render_diff(files, limit=DIFF_LIMIT)
    given.folder.mkdir(parents=True, exist_ok=True)
    answers: list[TriageAnswer | None] = []
    for i in range(1, ASKED + 1):
        request = given.folder / f"{name}-{i}.md"
        answer = given.folder / f"{name}-{i}.json"
        if not request.exists():
            text = render_request(
                template,
                number=name,
                diff=diff,
                differences=differences,
                failed=failed,
                tests=tests,
                answer=str(answer),
            )
            request.write_text(text, encoding="utf-8", newline="\n")
        answers.append(read_answer(answer.read_text(encoding="utf-8")) if answer.exists() else None)
    return {
        "number": name,
        "answers": [answer.verdict if answer else None for answer in answers],
        "models": [answer.model if answer else None for answer in answers],  # 2780
        "dropped": dropped(answers),
    }


def _sources(folder: Path | None) -> dict[str, str]:
    if folder is None or not folder.is_dir():
        return {}
    return {
        path.relative_to(folder).as_posix(): path.read_text(encoding="utf-8", errors="replace")
        for path in sorted(folder.rglob("*.gd"))
        if path.name not in LEFT_OUT
    }
