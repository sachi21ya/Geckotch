"""Find secrets written into YAML so that loading can refuse them (spec 8, B10, ADR-0007).

Two independent checks:

* Token-shaped values (API keys, GitHub/Slack tokens, AWS keys, private keys) are
  searched in the raw text, so comments are covered too.
* In the parsed data, keys named like secrets are refused where the caller says key
  names matter, and long random-looking strings are refused everywhere except in
  path fields (UI and image paths, the Godot executable and project), whose long paths
  look random to any heuristic (a temp folder did, 11/27).
"""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass

from core.i18n import Msg, t
from core.schema.issues import Location, Position
from core.schema.yaml_source import YamlValue

type KeyScope = Callable[[Location], bool]

_PREVIEW_LENGTH = 4
_NOT_AFTER_ALNUM = r"(?<![A-Za-z0-9])"
_TOKEN_PATTERNS: tuple[tuple[Msg, re.Pattern[str]], ...] = (
    (
        Msg.SECRET_KIND_API_KEY,
        re.compile(
            _NOT_AFTER_ALNUM + r"sk-(?=[\w-]*[A-Z])(?=[\w-]*[a-z])(?=[\w-]*[0-9])[\w-]{32,}",
            re.ASCII,
        ),
    ),
    (
        Msg.SECRET_KIND_GITHUB_TOKEN,
        re.compile(
            _NOT_AFTER_ALNUM + r"(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_\w{30,})", re.ASCII
        ),
    ),
    (
        Msg.SECRET_KIND_AWS_KEY,
        re.compile(_NOT_AFTER_ALNUM + r"(?:AKIA|ASIA)[0-9A-Z]{16}(?![A-Za-z0-9])"),
    ),
    (Msg.SECRET_KIND_SLACK_TOKEN, re.compile(_NOT_AFTER_ALNUM + r"xox[abposr]-[A-Za-z0-9-]{10,}")),
    (Msg.SECRET_KIND_PRIVATE_KEY, re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
)

_SECRET_KEY_NAMES = frozenset({"api_key", "password", "secret", "token"})
_PATH_FIELDS = frozenset({"ui", "image", "executable", "project"})  # long paths look random

# Random-string heuristic, tuned against random base64/alphanumeric tokens and real UI
# paths (ADR-0007): long, mixes cases and digits, high entropy, few dictionary-like words.
_LONG_RUN = re.compile(r"[A-Za-z0-9+/_-]{40,}={0,2}")
_WORD = re.compile(r"[A-Z]?[a-z]{3,}|[A-Z]{2,}(?![a-z])")
_MIN_RANDOM_LENGTH = 40
_MIN_ENTROPY_BITS = 4.2
_MAX_WORD_COVERAGE = 0.65


@dataclass(frozen=True)
class SecretFinding:
    message: str
    location: Location = ()
    position: Position | None = None  # known directly for matches in the raw text
    on_key: bool = False


def find_secrets_in_text(text: str) -> list[SecretFinding]:
    findings: list[SecretFinding] = []
    for kind, pattern in _TOKEN_PATTERNS:
        for match in pattern.finditer(text):
            message = _value_message(kind, match.group())
            findings.append(SecretFinding(message, position=_text_position(text, match.start())))
    return findings


def find_secrets_in_data(data: YamlValue, check_key_names: KeyScope) -> list[SecretFinding]:
    findings: list[SecretFinding] = []
    _walk(data, (), check_key_names, findings)
    return findings


def _walk(
    value: YamlValue, location: Location, check_key_names: KeyScope, findings: list[SecretFinding]
) -> None:
    if isinstance(value, dict):
        for key, child in value.items():
            child_location = (*location, key)
            if key.lower() in _SECRET_KEY_NAMES and check_key_names(child_location):
                message = t(Msg.SECRET_KEY, key=key)
                findings.append(SecretFinding(message, child_location, on_key=True))
                continue
            _walk(child, child_location, check_key_names, findings)
    elif isinstance(value, list):
        for index, item in enumerate(value):
            _walk(item, (*location, index), check_key_names, findings)
    elif isinstance(value, str) and not (location and location[-1] in _PATH_FIELDS):
        for run in _LONG_RUN.finditer(value):
            if _looks_random(run.group()):
                message = _value_message(Msg.SECRET_KIND_RANDOM_STRING, run.group())
                findings.append(SecretFinding(message, location))
                break


def _looks_random(run: str) -> bool:
    body = run.rstrip("=")
    if len(body) < _MIN_RANDOM_LENGTH:
        return False
    if not (
        any(char.isupper() for char in body)
        and any(char.islower() for char in body)
        and any(char.isdigit() for char in body)
    ):
        return False
    if _entropy_bits(body) < _MIN_ENTROPY_BITS:
        return False
    covered = sum(len(word.group()) for word in _WORD.finditer(body))
    return covered / len(body) < _MAX_WORD_COVERAGE


def _entropy_bits(text: str) -> float:
    counts = Counter(text)
    return -sum(n / len(text) * math.log2(n / len(text)) for n in counts.values())


def _value_message(kind: Msg, secret: str) -> str:
    return t(Msg.SECRET_VALUE, kind=t(kind), preview=secret[:_PREVIEW_LENGTH])


def _text_position(text: str, offset: int) -> Position:
    line_start = text.rfind("\n", 0, offset) + 1
    return Position(text.count("\n", 0, offset) + 1, offset - line_start + 1)
