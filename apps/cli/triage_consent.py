"""The person's yes to triage (ADR-0121): a find's diff and values go to a model only after it.

Triage sends what a check found (the diff, the values that differed, the tests that named them)
to a fresh ``claude -p`` under the person's own Claude Code login. The yes is given on the page
(the person, not their agent) and kept in the game's NightPlay folder, beside its checks; each
observe check reads it as it starts. Without it the check judges as before and its report says
v6's numbers do not hold.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, ConfigDict, ValidationError

CONSENT = "triage-consent.json"


class Consent(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    yes: bool
    at: str  # when it was given, local time


def consented(place: Path) -> bool:
    """``place``: the game's NightPlay folder (``default_place``)."""
    path = place / CONSENT
    if not path.is_file():
        return False
    try:
        return Consent.model_validate_json(path.read_text(encoding="utf-8")).yes
    except ValidationError:
        return False


def give_consent(place: Path, *, at: str) -> None:
    place.mkdir(parents=True, exist_ok=True)
    text = Consent(yes=True, at=at).model_dump_json(indent=1) + "\n"
    (place / CONSENT).write_text(text, encoding="utf-8")
