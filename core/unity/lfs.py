"""Assets Unity could not load, and git LFS pointers (ADR-0161 addendum 28): a repository whose
LFS contents were not fetched has each such file as its pointer, a few lines of text Unity
cannot read as the scene, prefab or texture it names."""

from __future__ import annotations

import re

POINTER = b"version https://git-lfs.github.com/spec/v1"  # a pointer's first line (git LFS spec)
BOM = b"\xef\xbb\xbf"
# Unity's words when it could not load an asset (a scene, a YAML asset, an imported file)
_FAILED = (
    "File may be corrupted",
    "Unable to parse file",
    "File could not be read",
    "is corrupted!",
)
_PATH = re.compile(r"\b((?:Assets|Packages)/[^'\":\r\n]+?\.\w+)(?=['\":\s]|$)")


def load_failures(text: str) -> list[str]:
    """The project's files Unity's log says it could not load, each once in the log's order."""
    found: dict[str, None] = {}
    for line in text.splitlines():
        if any(words in line for words in _FAILED):
            path = _PATH.search(line)
            if path:
                found[path.group(1)] = None
    return list(found)


def is_pointer(head: bytes) -> bool:
    """Whether a file that starts with ``head`` is a git LFS pointer, not its contents."""
    return head.removeprefix(BOM).startswith(POINTER)
