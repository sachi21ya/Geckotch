"""Look up user-facing messages by key (CLAUDE.md: Japanese text lives in i18n resources).

ja.toml holds every message, and en.toml every message in English (PM 11/28: stage 1, rc16,
the page, doctor, setup/init and the settings files' errors; stage 2, rc17, the rest). Should
en.toml lack one, a run in English says it in Japanese. Which language a run speaks is chosen
once, as it starts (apps/language.py); Japanese until then.
"""

from __future__ import annotations

import tomllib
from collections.abc import Mapping
from functools import cache
from importlib import resources

from core.i18n.keys import Msg

BASE = "ja"
LOCALES = ("ja", "en")
_active = BASE


def _flatten(table: Mapping[str, object], prefix: str = "") -> dict[str, str]:
    flat: dict[str, str] = {}
    for key, value in table.items():
        full_key = f"{prefix}{key}"
        if isinstance(value, Mapping):
            flat.update(_flatten(value, f"{full_key}."))
        elif isinstance(value, str):
            flat[full_key] = value
        else:
            raise TypeError(f"message {full_key!r} must be a string")
    return flat


@cache
def _table(code: str) -> Mapping[str, str]:
    text = resources.files("core.i18n").joinpath(f"{code}.toml").read_text(encoding="utf-8")
    return _flatten(tomllib.loads(text))


@cache
def _merged(code: str) -> Mapping[str, str]:
    if code == BASE:
        return _table(BASE)
    return {**_table(BASE), **_table(code)}  # what the language lacks is said in Japanese


def set_locale(code: str) -> None:
    """Speak ``code`` from now on (ja or en)."""
    global _active
    if code not in LOCALES:
        raise ValueError(f"no messages for {code!r}: {', '.join(LOCALES)}")
    _active = code


def locale() -> str:
    return _active


def messages() -> Mapping[str, str]:
    """Return every message of the active locale, keyed by dotted message key."""
    return _merged(_active)


def t(key: Msg, /, **params: object) -> str:
    """Return the message for ``key`` with ``params`` filled in."""
    return messages()[key.value].format(**params)
