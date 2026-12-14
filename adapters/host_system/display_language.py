"""The display language of this PC, as a locale name ("en-US", "ja-JP"), or None (rc16).

On Windows, the user's UI language (GetUserDefaultUILanguage, LCIDToLocaleName); elsewhere the
locale Python reads from the environment. Nothing is changed, only read.
"""

from __future__ import annotations

import locale
import os

_LOCALE_NAME_MAX = 85


def display_language() -> str | None:
    if os.name == "nt":
        return _windows()
    name = locale.getlocale()[0]
    return name.replace("_", "-") if name else None


def _windows() -> str | None:
    import ctypes

    try:
        kernel32 = ctypes.windll.kernel32
        lcid = kernel32.GetUserDefaultUILanguage()
        buffer = ctypes.create_unicode_buffer(_LOCALE_NAME_MAX)
        if kernel32.LCIDToLocaleName(lcid, buffer, _LOCALE_NAME_MAX, 0) == 0:
            return None
        return buffer.value or None
    except (AttributeError, OSError):
        return None


__all__ = ["display_language"]
