"""What Unity's own log says (ADR-0161): a missing licence, the project open in another
Editor, a native crash, and C# that did not compile."""

from __future__ import annotations

import re
from typing import NamedTuple

# Unity's own words when it has no licence to run with (seen 12/18 on 2022.3: exit 1)
_NO_LICENCE = re.compile(
    r"No valid Unity Editor licen[cs]e|No ULF licen[cs]e found|Licen[cs]e is not active",
    re.IGNORECASE,
)
# The licensing client's line when the licence was found: a "No ULF license found" after it is
# a passing server error, not a missing licence (seen 12/19 beside a native crash). 2022.3 says
# "entitlements"; Unity 6 (6000.7.1f1, 12/20) says only "entitlement details"
_ENTITLED = re.compile(r"Successfully resolved entitlement(?:s|\s+details)", re.IGNORECASE)
# Unity's own words when it crashes (seen 12/19: the crash handler's line, after a fatal error)
_CRASH = re.compile(
    r"A crash has been intercepted by the crash handler|Native Crash Reporting|Crash!!!",
    re.IGNORECASE,
)
# The compiler's error lines, and batch mode's own line when it stops at them
_COMPILE = re.compile(r"\berror CS\d{4}\b|Scripts have compiler errors")
# One of the compiler's error lines: its CS number
_ERROR_LINE = re.compile(r"\berror (CS\d{4})\b")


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


class CompileErrors(NamedTuple):
    """The compiler's error lines summed up (ADR-0161 addendum 19)."""

    codes: dict[str, int]  # each CS number and its lines, in the order first said
    lines: int  # error lines, each counted once
    first: str  # the first one, "" when none


# A platform's build support missing from this Unity (ADR-0161 addendum 26): an Editor script
# that uses UnityEditor.<platform> gives CS0234 for that namespace
_MODULE_ERROR = re.compile(
    r"^(?P<file>.+?)\(\d+,\d+\): error CS0234: The type or namespace name '(?P<name>\w+)' "
    r"does not exist in the namespace 'UnityEditor'"
)
_EDITOR_FOLDER = re.compile(r"(?:^|[/\\])Editor[/\\]")
# Unity Hub's names for the build supports (Mac Build Support, iOS Build Support, ...)
PLATFORMS = {"OSXStandalone": "Mac", "WindowsStandalone": "Windows",
             "LinuxStandalone": "Linux", "iOS": "iOS", "Android": "Android", "WebGL": "WebGL",
             "tvOS": "tvOS", "VisionOS": "visionOS"}  # fmt: skip


def missing_build_support(text: str) -> tuple[list[str], list[str]]:
    """The platforms whose build support the log's CS0234 errors of Editor scripts say this
    Unity lacks (Unity Hub's names), and those scripts, each once in the log's order."""
    modules: dict[str, None] = {}
    files: dict[str, None] = {}
    for raw in text.splitlines():
        found = _MODULE_ERROR.search(raw.strip())
        if found is None or not _EDITOR_FOLDER.search(found.group("file")):
            continue
        name = found.group("name")
        platform = PLATFORMS.get(name) or (name.removesuffix("Standalone")
                                           if name.endswith("Standalone") else None)  # fmt: skip
        if platform:
            modules[platform] = None
            files[found.group("file")] = None
    return list(modules), list(files)


def compile_errors(text: str) -> CompileErrors:
    """Unity says each error twice, as the compiler's output and again as a log line: a line
    said again is not counted again."""
    seen: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        found = _ERROR_LINE.search(line)
        if found and line not in seen:
            seen[line] = found.group(1)
    codes: dict[str, int] = {}
    for code in seen.values():
        codes[code] = codes.get(code, 0) + 1
    return CompileErrors(codes, len(seen), next(iter(seen), ""))
