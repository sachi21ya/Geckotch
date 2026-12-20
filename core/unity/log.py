"""What Unity's own log says (ADR-0161): a missing licence, the project open in another
Editor, a native crash, and C# that did not compile."""

from __future__ import annotations

import re

# Unity's own words when it has no licence to run with (seen 12/18 on 2022.3: exit 1)
_NO_LICENCE = re.compile(
    r"No valid Unity Editor licen[cs]e|No ULF licen[cs]e found|Licen[cs]e is not active",
    re.IGNORECASE,
)
# The licensing client's line when the licence was found: a "No ULF license found" after it is
# a passing server error, not a missing licence (seen 12/19 beside a native crash)
_ENTITLED = re.compile(r"Successfully resolved entitlements", re.IGNORECASE)
# Unity's own words when it crashes (seen 12/19: the crash handler's line, after a fatal error)
_CRASH = re.compile(
    r"A crash has been intercepted by the crash handler|Native Crash Reporting|Crash!!!",
    re.IGNORECASE,
)
# The compiler's error lines, and batch mode's own line when it stops at them
_COMPILE = re.compile(r"\berror CS\d{4}\b|Scripts have compiler errors")


# Unity's words when another Editor has the project open (its Temp/UnityLockfile)
_PROJECT_OPEN = re.compile(
    r"another Unity instance is running with this project open", re.IGNORECASE
)


def project_open(text: str) -> bool:
    return _PROJECT_OPEN.search(text) is not None


def licence_missing(text: str) -> bool:
    """Unity's words for no licence, when the licensing client did not say it found one."""
    return _NO_LICENCE.search(text) is not None and _ENTITLED.search(text) is None


def crashed(text: str) -> bool:
    return _CRASH.search(text) is not None


def compile_failed(text: str) -> bool:
    return _COMPILE.search(text) is not None
