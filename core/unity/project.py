"""A Unity project as files (ADR-0161): which Editor it was made with, where Unity Hub puts that
Editor, and the folders Unity makes for itself.

A project is a folder with ``ProjectSettings/ProjectVersion.txt``; its line
``m_EditorVersion: 2022.3.22f1`` names the Editor. Unity Hub installs each version in
``<Program Files>/Unity/Hub/Editor/<version>/Editor/Unity.exe``. ``.meta`` files are the
game's own (they hold every asset's GUID) and stay in each version.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from pathlib import PurePath

VERSION_FILE = "ProjectSettings/ProjectVersion.txt"
_VERSION = re.compile(r"^m_EditorVersion:\s*(\S+)\s*$", re.MULTILINE)
# Made by Unity for itself, never the game's: the import cache, the open Editor's files (its
# UnityLockfile), the IDE's build output, logs and one person's settings
UNITY_OWN = ("Library", "Temp", "obj", "Logs", "UserSettings")
HUB_EDITOR = ("Unity", "Hub", "Editor")
META = ".meta"
ASSETS = "Assets"
OBSERVE_PACKAGE = "com.geckotch.observe"
TEST_FRAMEWORK = "com.unity.test-framework"


def editor_version(text: str) -> str | None:
    """The Editor version ProjectVersion.txt names; None when it names none."""
    found = _VERSION.search(text)
    return found.group(1) if found else None


def hub_editor(program_files: str, version: str) -> PurePath:
    """Where Unity Hub puts the Editor of ``version`` under ``program_files``."""
    return PurePath(program_files, *HUB_EDITOR, version, "Editor", "Unity.exe")


def project_dirs(names: Iterable[str]) -> list[str]:
    """The folders (``.`` at the top) of the files ``names`` (``/``-separated) that hold a Unity
    project, sorted."""
    found = set()
    for name in names:
        if name == VERSION_FILE:
            found.add(".")
        elif name.endswith("/" + VERSION_FILE):
            found.add(name[: -len(VERSION_FILE) - 1])
    return sorted(found)


def unity_own(path: str) -> bool:
    """Whether ``path`` (``/``-separated) is in a folder Unity makes for itself."""
    return any(part in UNITY_OWN for part in path.split("/")[:-1])


def _hidden(part: str) -> bool:
    """Names Unity imports no asset from, so gives no .meta: ``.name``, ``name~``."""
    return part.startswith(".") or part.endswith("~")


def missing_meta(tracked: Iterable[str]) -> list[str]:
    """The assets under Assets/ (files and the folders above them) among the ``/``-separated
    paths git tracks whose .meta git does not track, sorted. Without it, Unity gives the asset a
    new GUID in every copy, and a writer's tree would hold .meta files the game never had."""
    names = set(tracked)
    assets: set[str] = set()
    for name in names:
        parts = name.split("/")
        if parts[0] != ASSETS or name.endswith(META) or any(_hidden(p) for p in parts[1:]):
            continue
        assets.update("/".join(parts[:depth]) for depth in range(2, len(parts) + 1))
    return sorted(a for a in assets if a + META not in names)


def observe_installed(manifest: str | None, embedded: bool) -> bool:
    """Whether a project has the Observe package: embedded in Packages/, or a dependency of
    Packages/manifest.json (``manifest``, its text; None when there is none)."""
    if embedded:
        return True
    if manifest is None:
        return False
    try:
        dependencies = json.loads(manifest).get("dependencies", {})
    except (ValueError, AttributeError):
        return False
    return isinstance(dependencies, dict) and OBSERVE_PACKAGE in dependencies


def core_test_framework(version: str | None) -> bool:
    """Unity 6 (6000.x) and later ship the Test Framework with the Editor as a core package, and
    a new project's manifest does not list it (ADR-0161 addendum 16)."""
    major = (version or "").split(".", 1)[0]
    return major.isdigit() and int(major) >= 6000


def has_test_framework(manifest: str | None, lock: str | None) -> bool:
    """Whether a project has Unity's Test Framework, which -runTests and the writer's tests need:
    a dependency of Packages/manifest.json, or one Packages/packages-lock.json lists (another
    package, such as com.unity.feature.development, may bring it). Texts; None when absent."""
    return any(TEST_FRAMEWORK in _dependencies(text) for text in (manifest, lock))


def with_test_framework(manifest: str, version: str) -> str | None:
    """Packages/manifest.json's text with the Test Framework ``version`` as a dependency of its
    own; None when it lists it already, or its text is not a manifest (ADR-0161 addendum 33).
    Only a direct dependency gives Assets/Editor's code NUnit: one that another package brings
    (packages-lock.json) does not."""
    try:
        data = json.loads(manifest)
    except ValueError:
        return None
    found = data.setdefault("dependencies", {}) if isinstance(data, dict) else None
    if not isinstance(found, dict) or TEST_FRAMEWORK in found:
        return None
    found[TEST_FRAMEWORK] = version
    return json.dumps(data, indent=2) + "\n"


def _dependencies(text: str | None) -> dict[str, object]:
    if text is None:
        return {}
    try:
        found = json.loads(text).get("dependencies", {})
    except (ValueError, AttributeError):
        return {}
    return found if isinstance(found, dict) else {}
