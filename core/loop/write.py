"""The write stage's pure parts (ADR-0088): a test writer works in a game tree of its own,
and what it hands back is checked before any bench sees it.

The writer gets only what the writers of v4 and G3 got: the game's base tree (no .git, no
NightPlay files), the helper np_observe.gd, the request and, for entry tests, the scene's
snapshot. These are the request's marks, which files of the game the writer may change (its
tests folder; Godot writes its own import files), which paths are outside the game, and the
paths no writer may name: the notes, every game repository (its branches hold the answers),
the hidden sets.

The deny patterns break their words with a one-letter class, so this file does not trip the
grep when a writer reads it.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping

from core.loop import csharp, deny
from core.loop.gate import DENY_RULES, DenyHit, _tool_inputs
from core.unity.project import unity_own

MARK = re.compile(r"@([A-Z_]+)@")
GODOT_OWN = ".godot"  # Godot's import cache: a folder of that name at any depth
GODOT_OWN_SUFFIXES = (".import", ".uid")  # what Godot writes beside the files it imports
# Made by the import only when new: a translation built from a csv (PM 11/26, writer B).
# One the game already had that changed still counts, as any other file of the game.
GODOT_NEW_SUFFIXES = (".translation",)

# The make stage's rules, and what only a writer must not name (the developers' own,
# core/loop/deny_local.py)
WRITER_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    *DENY_RULES,
    *((rule, re.compile(pattern)) for rule, pattern in deny.WRITER_RULES),
)

_DRIVE = re.compile(r"(?<![A-Za-z0-9])[A-Za-z]:[\\/](?!/)")
_POSIX_HOME = re.compile(r"(?<![\w.])/(?:[a-z]/|Users/|home/)")


def fill_request(text: str, values: Mapping[str, str]) -> str:
    """The request with every ``@MARK@`` put in; a mark with no value is a ValueError."""
    missing = sorted({m.group(1) for m in MARK.finditer(text)} - set(values))
    if missing:
        raise ValueError("no value for " + ", ".join(f"@{name}@" for name in missing))
    return MARK.sub(lambda m: values[m.group(1)], text)


def _godot_own(path: str, *, new: bool) -> bool:
    if GODOT_OWN in path.split("/")[:-1] or path.endswith(GODOT_OWN_SUFFIXES):
        return True
    return new and path.endswith(GODOT_NEW_SUFFIXES)


def changed_files(
    before: Mapping[str, str], after: Mapping[str, str], *, tests: str, engine: str = "godot"
) -> list[str]:
    """The game's files (path -> sha1) the writer added, changed or deleted, outside its
    tests folder and the engine's own files, sorted. Unity's own (ADR-0161): its folders
    (Library, Temp, ...) and the new ``.meta`` of the tests folder and of the folders above it
    (Assets/Editor.meta when Assets/Editor was made for the tests); any other ``.meta`` is the
    game's, as Godot's ``.uid`` is not."""
    keys = set(before) | set(after)
    folder = tests.rstrip("/")
    return sorted(
        path
        for path in keys
        if before.get(path) != after.get(path)
        and not path.startswith(folder + "/")
        and not _engine_own(path, new=path not in before, engine=engine, tests=folder)
    )


def _engine_own(path: str, *, new: bool, engine: str, tests: str) -> bool:
    if engine == "unity":  # a new .meta of the tests folder or a folder above it, made for it
        folder = path.removesuffix(".meta")
        return unity_own(path) or (new and path.endswith(".meta") and
                                   (tests + "/").startswith(folder + "/"))  # fmt: skip
    return _godot_own(path, new=new)


def outside_paths(text: str, *, engine: str = "godot") -> list[int]:
    """The lines (1-based) of a test file that name a path outside the game: a drive
    (a letter, a colon and a slash), or a drive, Users or home folder in the bash form. A path only
    in a comment is not counted: the test never opens it (PM 11/30, 23 refused in one trial).
    ``engine``: Godot's comments are GDScript's ``#``, Unity's C#'s ``//`` and ``/* */``
    (ADR-0161 addendum 18)."""
    lines = csharp.code_lines(text) if engine == "unity" else _code_lines(text)
    return [
        number
        for number, line in enumerate(lines, start=1)
        if _DRIVE.search(line) or _POSIX_HOME.search(line)
    ]


def _code_lines(text: str) -> list[str]:
    """Each line of a GDScript file without its comment (``#`` outside a string); strings,
    triple-quoted ones over several lines too, are kept."""
    lines: list[str] = []
    quote = ""  # the open string's quote: ", ', \"\"\" or '''; "" outside a string
    for line in text.splitlines():
        kept: list[str] = []
        i = 0
        while i < len(line):
            char = line[i]
            if quote:
                if char == "\\":
                    kept.append(line[i : i + 2])
                    i += 2
                    continue
                if line.startswith(quote, i):
                    kept.append(quote)
                    i += len(quote)
                    quote = ""
                    continue
            elif char == "#":
                break
            elif char in "\"'":
                quote = char * 3 if line.startswith(char * 3, i) else char
                kept.append(quote)
                i += len(quote)
                continue
            kept.append(char)
            i += 1
        if len(quote) == 1:
            quote = ""  # a one-quote string does not go on to the next line
        lines.append("".join(kept))
    return lines


def writer_deny_hits(lines: Iterable[str]) -> list[DenyHit]:
    """As the make stage's ``deny_hits``: only what the writer called a tool with counts."""
    hits: list[DenyHit] = []
    for number, line in enumerate(lines, start=1):
        for called in _tool_inputs(line):
            text = re.sub(r"\\+", "/", called.lower())
            hits.extend(DenyHit(number, rule) for rule, p in WRITER_RULES if p.search(text))
    return hits
