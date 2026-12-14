"""Sorting a find by what the change meant (ADR-0061).

Comparing with the base finds every change of behaviour, the ones the change's author meant
too (a renamed node, a rebuilt scene, a new text). Each find is put to a model twice, apart:
the diff, the values both branch runs showed otherwise, the tests that failed in both and
the tests that printed them, under a neutral number (no branch name, no commit message).
The find is dropped only when both answers say the difference is the direct result of a
change the author meant; an answer that cannot be read keeps it. Sorting only drops.
"""

from __future__ import annotations

import difflib
import hashlib
import json
import re
from collections.abc import Iterable, Mapping, Sequence
from pathlib import PurePosixPath
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from core.i18n import Msg, t
from core.model.external import FileChange
from core.observe.compare import Difference, ObservedVerdict, group

ASKED = 2  # answers a find needs before it can be dropped
NOTES = (".md",)  # for people: the game does not read them
VALUES_SHOWN = 60
VALUE_LIMIT = 1_500  # characters of one value (a whole scene file can be one value)
VALUES_LIMIT = 30_000  # characters of all the values shown
_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.S)
# The one model triage asks unless told another (PM np-pm-3 12/01, verification-plan 2780):
# the CLI's own default, written down, so the answers do not change with it.
TRIAGE_MODEL = "claude-sonnet-5-5"


class TriageAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    verdict: Literal["intended", "behavior"]
    reason: str = Field(min_length=1, max_length=4000)
    # Who answered, as the asker wrote it (never as the answer says): None for an answer
    # written before 12/01 or outside loop triage (an agent writing the file itself).
    model: str | None = Field(default=None, min_length=1, max_length=200)


def read_answer(text: str | None) -> TriageAnswer | None:
    """An answer as the model wrote it; None when it is not one."""
    if text is None:
        return None
    fenced = _FENCE.search(text)
    body = fenced.group(1) if fenced else text
    try:
        return TriageAnswer.model_validate(json.loads(body.strip()))
    except (ValueError, ValidationError):
        return None


def dropped(answers: Sequence[TriageAnswer | None]) -> bool:
    return len(answers) >= ASKED and all(
        answer is not None and answer.verdict == "intended" for answer in answers
    )


def number(branch: str) -> str:
    """A neutral name for a find: it says nothing of the branch."""
    return hashlib.sha1(f"nightplay-triage:{branch}".encode()).hexdigest()[:6]


def shared(verdicts: Sequence[ObservedVerdict]) -> tuple[tuple[Difference, ...], tuple[str, ...]]:
    """The differences and failed tests every run showed alike."""
    if not verdicts:
        return (), ()
    keys = set.intersection(*({(d.key, d.branch) for d in v.differences} for v in verdicts))
    failed = set.intersection(*(set(verdict.failed) for verdict in verdicts))
    differences = tuple(d for d in verdicts[0].differences if (d.key, d.branch) in keys)
    return differences, tuple(sorted(failed))


def render_diff(files: Iterable[FileChange], *, limit: int) -> str:
    parts: list[str] = []
    for file in files:
        if PurePosixPath(file.path).suffix.lower() in NOTES:
            continue
        if file.binary or (file.old is None and file.new is None):
            parts.append(f"{file.path}: {t(Msg.TRIAGE_NOT_TEXT)}")
            continue
        parts.append(
            "".join(
                difflib.unified_diff(
                    (file.old or "").splitlines(keepends=True),
                    (file.new or "").splitlines(keepends=True),
                    f"a/{file.path}",
                    f"b/{file.path}",
                )
            )
        )
    return _cut("\n".join(parts), limit)


def naming_tests(keys: Iterable[str], failed: Iterable[str], files: Mapping[str, str]) -> list[str]:
    """The test files whose name or text names a value's name or a failed test."""
    names = {group(key) for key in keys} | {test.split(".")[-1] for test in failed}
    names |= {test.split(".")[0] for test in failed}
    names.discard("")
    return [
        path
        for path, text in files.items()
        if any(name in text or name in PurePosixPath(path).stem for name in names)
    ]


def render_request(
    template: str,
    *,
    number: str,
    diff: str,
    differences: Sequence[Difference],
    failed: Sequence[str],
    tests: Sequence[tuple[str, str]],
    answer: str,
) -> str:
    gone = t(Msg.TRIAGE_GONE)
    none = t(Msg.TRIAGE_NONE)
    values = [
        f"- {d.key}: {_cut(d.base, VALUE_LIMIT)} → "
        f"{_cut(d.branch, VALUE_LIMIT) if d.branch is not None else gone}"
        for d in differences[:VALUES_SHOWN]
    ]
    if len(differences) > VALUES_SHOWN:
        values.append(t(Msg.TRIAGE_MORE, count=len(differences) - VALUES_SHOWN))
    values = [_cut("\n".join(values), VALUES_LIMIT)] if values else []
    sources = [f"### {path}\n\n```gdscript\n{text}\n```" for path, text in tests]
    fill = {
        "{number}": number,
        "{diff}": f"```diff\n{diff}\n```",
        "{values}": "\n".join(values) or none,
        "{failed}": "\n".join(f"- {test}" for test in failed) or none,
        "{tests}": "\n\n".join(sources) or none,
        "{answer}": answer,
    }
    return re.sub("|".join(re.escape(key) for key in fill), lambda m: fill[m.group(0)], template)


def _cut(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + "\n" + t(Msg.TRIAGE_CUT, limit=limit)
