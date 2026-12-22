"""Compile errors only in code the players never get (ADR-0161 addendum 32). Unity leaves out of
a build every script under a folder named exactly ``Editor`` that no runtime asmdef takes in,
and every test assembly (its asmdef needs the test runner). When this Unity cannot compile such
code (a platform's build support missing, a test package the game no longer has), the version
compiles without it, and the tests then say what the players would see. The AI's own tests are
never such code: they sit in an Editor folder, and an error in them is the change's or the AI's."""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping
from pathlib import PurePosixPath

# the Test Framework's assemblies, by name or by their GUIDs as asmdefs reference them
TEST_RUNNER = ("TestRunner", "27619889b8ba8c24980f49ee34dbb44a", "0acc523941302664db1f4e527237feb3")
EDITOR = "Editor"
ASMDEF = ".asmdef"
# a compiler error line: its file (the project's path, or a full one), line and column
_ERROR_LINE = re.compile(r"\berror CS\d{4}\b")
_FILE_ERROR = re.compile(r"(?P<file>(?:[A-Za-z]:)?[^:()\n]+?\.cs)\(\d+,\d+\): error CS\d{4}\b")
_GIT_LINE = re.compile(r"^diff --git a/(.*) b/(.*)$")


def error_files(text: str) -> list[str] | None:
    """The files the log's compiler errors are in, each once in the log's order, with forward
    slashes; None when it said no error, or an error not in a C# file of the project."""
    found: dict[str, None] = {}
    for raw in text.splitlines():
        if not _ERROR_LINE.search(raw):
            continue
        match = _FILE_ERROR.search(raw)
        if match is None:
            return None
        found[match.group("file").strip().replace("\\", "/")] = None
    return list(found) or None


def is_test_assembly(asmdef: str) -> bool:
    """Whether an asmdef's assembly is a test one: it is built only with UNITY_INCLUDE_TESTS, or
    references the test runner."""
    data = _json(asmdef)
    words = [*_texts(data.get("defineConstraints")), *_texts(data.get("references")),
             *_texts(data.get("optionalUnityReferences"))]  # fmt: skip
    return any(word == "UNITY_INCLUDE_TESTS" or word == "TestAssemblies"
               or any(name in word for name in TEST_RUNNER) for word in words)  # fmt: skip


def is_editor_assembly(asmdef: str) -> bool:
    """Whether an asmdef's assembly is built for the Editor alone."""
    return _texts(_json(asmdef).get("includePlatforms")) == [EDITOR]


def droppable(files: Iterable[str], *, tests: str, asmdefs: Mapping[str, str]) -> bool:
    """Whether every file (the project's paths) is code the players never get and not the AI's
    tests (``tests``, the project's folder). ``asmdefs``: each asmdef of the project (its path)
    and its text; a file belongs to the nearest one above it."""
    listed = list(files)
    return bool(listed) and all(_unplayed(path, tests.rstrip("/"), asmdefs) for path in listed)


def in_diff(files: Iterable[str], diff: str, *, inside: str) -> list[str]:
    """The files (the project's paths) a git diff changes; ``inside``: the project's folder in
    the repository ("." at the top)."""
    prefix = "" if inside in ("", ".") else inside.rstrip("/") + "/"
    changed: set[str] = set()
    for line in diff.splitlines():
        match = _GIT_LINE.match(line)
        if match:
            changed.update(match.groups())
    return [path for path in files if prefix + path in changed]


def _unplayed(path: str, tests: str, asmdefs: Mapping[str, str]) -> bool:
    if path == tests or path.startswith(tests + "/"):
        return False
    folders = PurePosixPath(path).parent
    owner = _owner(folders, asmdefs)
    if owner is not None and is_test_assembly(owner):
        return True
    return EDITOR in folders.parts and (owner is None or is_editor_assembly(owner))


def _owner(folder: PurePosixPath, asmdefs: Mapping[str, str]) -> str | None:
    """The text of the asmdef nearest above ``folder``; None when none is."""
    by_folder = {str(PurePosixPath(path).parent): text for path, text in asmdefs.items()}
    for one in (folder, *folder.parents):
        if str(one) in by_folder:
            return by_folder[str(one)]
    return None


def _json(text: str) -> dict[str, object]:
    try:
        data = json.loads(text)
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _texts(value: object) -> list[str]:
    return [item for item in value if isinstance(item, str)] if isinstance(value, list) else []
