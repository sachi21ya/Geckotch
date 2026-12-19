"""What Unity's own log says (ADR-0161): a missing licence, and C# that did not compile."""

from __future__ import annotations

import re

# Unity's own words when it has no licence to run with (seen 12/18 on 2022.3: exit 1)
_NO_LICENCE = re.compile(
    r"No valid Unity Editor licen[cs]e|No ULF licen[cs]e found|Licen[cs]e is not active",
    re.IGNORECASE,
)
# The compiler's error lines, and batch mode's own line when it stops at them
_COMPILE = re.compile(r"\berror CS\d{4}\b|Scripts have compiler errors")


def licence_missing(text: str) -> bool:
    return _NO_LICENCE.search(text) is not None


def compile_failed(text: str) -> bool:
    return _COMPILE.search(text) is not None
