"""User-facing messages. Code refers to them by Msg key; the text lives in <locale>.toml."""

from core.i18n.catalog import locale, messages, set_locale, t
from core.i18n.keys import Msg

__all__ = ["Msg", "locale", "messages", "set_locale", "t"]
