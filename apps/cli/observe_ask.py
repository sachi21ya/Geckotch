"""The triage requests of one check asked as v6 asked them (ADR-0121; ``loop triage``, ADR-0073).

Each request in the folder that has no answer yet (``<number>-<i>.md``) is given, as it is, to a
fresh model. Its answer is checked (``TriageAnswer``) before it is written to
``<number>-<i>.json``, with the model that was asked written in it; an answer that is not one is
not written, so the find stays as observe judged it. The first error stops the asking.

With ``cache`` (ADR-0115), an answer is kept by what was asked: the request less where its answer
goes and the find's number, which of the two asks it is, and whom. The same request in a later
check gets the kept answer; only one not seen before goes to the model.

What each request cost is kept (PM np-pm-3 12/03, line 2876; ADR-0133): one JSON line per
request in the folder's ``costs.jsonl``, its cost as the CLI said (None from an ask that cannot
say it), 0 for a kept answer. The answer files stay as they were.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

from core.observe.triage import read_answer
from core.ports_ask import AskError, AskPort, CostedAskPort

COSTS = "costs.jsonl"


@dataclass(frozen=True)
class Asked:
    asked: int  # requests that had no answer
    written: int  # answers written (asked now, or kept from before)
    error: AskError | None  # what stopped the asking


def ask_folder(folder: Path, ask: AskPort, *, cache: Path | None, model: str) -> Asked:
    asked = written = 0
    for request in sorted(folder.glob("*-[12].md")):
        answer_file = request.with_suffix(".json")
        if answer_file.exists():
            continue
        asked += 1
        prompt = request.read_text(encoding="utf-8")
        key = _key(request, prompt, model) if cache is not None else None
        kept = _kept(cache, key)
        if kept is not None:
            answer_file.write_text(kept, encoding="utf-8")
            _spent(request, model, 0.0, kept=True)
            written += 1
            continue
        try:
            if isinstance(ask, CostedAskPort):
                answered = ask.ask_costed(prompt)
                said, cost = answered.text, answered.cost_usd
            else:
                said, cost = ask.ask(prompt), None
        except AskError as error:
            return Asked(asked, written, error)
        _spent(request, model, cost, kept=False)
        answer = read_answer(said)
        if answer is None:
            continue
        text = answer.model_copy(update={"model": model}).model_dump_json() + "\n"
        answer_file.write_text(text, encoding="utf-8")
        written += 1
        if cache is not None and key is not None:
            cache.mkdir(parents=True, exist_ok=True)
            (cache / key).write_text(text, encoding="utf-8")
    return Asked(asked, written, None)


def _spent(request: Path, model: str, cost: float | None, *, kept: bool) -> None:
    line = {"request": request.name, "model": model, "cost_usd": cost, "kept": kept}
    with (request.parent / COSTS).open("a", encoding="utf-8") as costs:
        costs.write(json.dumps(line) + "\n")


def _key(request: Path, prompt: str, model: str) -> str:
    """What was asked, less where its answer goes and the find's number; which ask; whom."""
    number, which = request.stem.rsplit("-", 1)
    answer = request.with_suffix(".json")
    text = prompt
    for form in {str(answer), answer.as_posix(), str(answer).replace("/", "\\")}:
        text = text.replace(form, "<answer>")
    text = text.replace(number, "<number>")
    return hashlib.sha1(f"{text}\n#{which}\n@{model}".encode()).hexdigest() + ".json"


def _kept(cache: Path | None, key: str | None) -> str | None:
    if cache is None or key is None:
        return None
    kept = cache / key
    if not kept.is_file():
        return None
    text = kept.read_text(encoding="utf-8")
    return text if read_answer(text) else None
