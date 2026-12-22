"""Unity's Test Framework added to D's copies when the project does not list it (ADR-0161
addendum 33). The writer's tests in Assets/Editor use NUnit, which only a direct dependency of
Packages/manifest.json gives; a project with none, or with one another package brings, does not
compile them (CS0246). The version is the one the Editor ships, so nothing is fetched. The
writer's tree (the version before) gets it before its import, the version after's tree the
same; the game's own project is never changed."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from pathlib import Path

from core.i18n import Msg, t
from core.unity.project import TEST_FRAMEWORK, with_test_framework

ADDED = "test_framework.json"  # in the writer's folder: the version added to the copies
_TGZ = re.compile(rf"^{re.escape(TEST_FRAMEWORK)}-(\d[\w.\-]*)\.tgz$")


def bundled_version(executable: Path) -> str | None:
    """The Test Framework's version the Editor at ``executable`` ships, or None: Unity 6's
    BuiltInPackages, an earlier Editor's Editor/ tarball (Windows and Linux: Editor/Data,
    macOS: Unity.app/Contents)."""
    for data in (executable.parent / "Data", executable.parent.parent):
        manager = data / "Resources" / "PackageManager"
        try:
            text = (manager / "BuiltInPackages" / TEST_FRAMEWORK / "package.json").read_text(
                encoding="utf-8"
            )
            version = json.loads(text).get("version")
        except (OSError, ValueError, AttributeError):
            version = None
        if isinstance(version, str) and version:
            return version
        tarballs = sorted(manager.glob(f"Editor/{TEST_FRAMEWORK}-*.tgz"))
        for tarball in tarballs:
            matched = _TGZ.match(tarball.name)
            if matched:
                return matched.group(1)
    return None


def add_to(game: Path, version: str) -> bool:
    """The Test Framework ``version`` written into ``game``'s Packages/manifest.json when it is
    not listed there; whether it was. A project with no manifest is left."""
    manifest = game / "Packages" / "manifest.json"
    try:
        text = manifest.read_text(encoding="utf-8")
    except OSError:
        return False
    added = with_test_framework(text, version)
    if added is None:
        return False
    manifest.write_text(added, encoding="utf-8", newline="\n")
    return True


def add_to_writer(game: Path, executable: Path, record: Path, echo: Callable[[str], None]) -> None:
    """The writer's tree: added, written down beside it and said, when the Editor ships one."""
    version = bundled_version(executable)
    if version is None or not add_to(game, version):
        return
    record.write_text(json.dumps({"version": version}) + "\n", encoding="utf-8")
    echo(t(Msg.DIFF_TEST_FRAMEWORK_ADDED, version=version))


def added(record: Path) -> str | None:
    """The version a writer's record says was added; None when nothing was."""
    try:
        data = json.loads(record.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    version = data.get("version") if isinstance(data, dict) else None
    return version if isinstance(version, str) and version else None
