"""Which language a run speaks (PM 11/28, rc16): NIGHTPLAY_LANG when it names en or ja, else
the display language of Windows: English for English, Japanese for anything else (the messages
English does not have yet are Japanese anyway). Every entry point calls ``use_language`` as it
starts; the page's background runs inherit the same environment and so choose the same."""

from __future__ import annotations

from collections.abc import Callable, Mapping

from core.i18n import set_locale

LANG_ENV = "NIGHTPLAY_LANG"


def choose_language(environ: Mapping[str, str], shown: Callable[[], str | None]) -> str:
    named = environ.get(LANG_ENV, "").strip().lower()
    for code in ("en", "ja"):
        if named.startswith(code):
            return code
    display = (shown() or "").lower()
    return "en" if display.startswith("en") else "ja"


def use_language(environ: Mapping[str, str]) -> str:
    from adapters.host_system.display_language import display_language

    code = choose_language(environ, display_language)
    set_locale(code)
    return code


__all__ = ["LANG_ENV", "choose_language", "use_language"]
