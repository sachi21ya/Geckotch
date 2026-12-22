"""A Unity game for NightPlay (ADR-0161): its project folder, its Editor version, and the Editor
that runs it (``NIGHTPLAY_UNITY``, else nightplay.yaml's ``unity.executable``, else Unity Hub's
Editor of the project's version under Program Files). Unity itself is never started here."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from apps.cli.diff_testfw import bundled_version
from apps.cli.godot_project import GLUE_FOLDER, PROJECT_FILE, ProjectError, find_game
from core.doctor import Line
from core.i18n import Msg, t
from core.schema import DefinitionError, load_project_config
from core.schema.unity import UnitySettings
from core.unity.project import (
    ASSETS,
    HUB_EDITOR,
    VERSION_FILE,
    core_test_framework,
    editor_version,
    has_test_framework,
    hub_editor,
    missing_meta,
)

UNITY_ENV = "NIGHTPLAY_UNITY"
PROGRAM_FILES = "ProgramFiles"
LOCKFILE = Path("Temp") / "UnityLockfile"  # an open Editor holds it, shared with nobody


@dataclass(frozen=True)
class UnityProject:
    game: Path  # the folder with Assets/ and ProjectSettings/
    version: str  # the Editor version the project names
    executable: Path  # Unity.exe, which may not be there
    platform: str  # EditMode or PlayMode


def _settings(folder: Path) -> UnitySettings | None:
    """The unity section of ``folder``'s nightplay/nightplay.yaml, when it says unity."""
    file = folder / GLUE_FOLDER / PROJECT_FILE
    if not file.is_file():
        return None
    config = load_project_config(file.read_text(encoding="utf-8"), str(file))
    if config.engine != "unity":
        return None
    return config.unity or UnitySettings()


def find_unity_project(start: Path) -> Path | None:
    """The Unity project for ``start``: the one its nightplay.yaml names (engine: unity), or
    ``start`` itself or the nearest folder above with ProjectSettings/ProjectVersion.txt."""
    start = start.resolve()
    try:
        settings = _settings(start)
    except DefinitionError:
        settings = None  # a broken nightplay.yaml: said by whatever reads it for its game
    if settings is not None:
        named = (start / GLUE_FOLDER / settings.project).resolve()
        return named if (named / VERSION_FILE).is_file() else None
    return next((p for p in (start, *start.parents) if (p / VERSION_FILE).is_file()), None)


def engine_of(folder: Path) -> str:
    """The engine of the game whose settings are in ``folder``: what its nightplay.yaml says
    (Godot unless it says unity; a broken file is Godot's loader's to say), else Unity for a
    Unity project with no Godot project, else Godot."""
    file = folder / GLUE_FOLDER / PROJECT_FILE
    if file.is_file():
        try:
            return load_project_config(file.read_text(encoding="utf-8"), str(file)).engine
        except DefinitionError:
            return "godot"
    if find_game(folder) is None and find_unity_project(folder) is not None:
        return "unity"
    return "godot"


def load_unity_project(game: Path, environ: Mapping[str, str]) -> UnityProject:
    """Raises ProjectError (no version), DefinitionError (a broken nightplay.yaml)."""
    settings = _settings(game) or UnitySettings()
    file = game / VERSION_FILE
    try:
        version = editor_version(file.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        version = None
    if version is None:
        raise ProjectError(t(Msg.UNITY_NO_VERSION, path=str(file)))
    raw = environ.get(UNITY_ENV) or settings.executable
    executable = Path(raw) if raw else Path(hub_editor(_programs(environ), version))
    return UnityProject(game, version, executable, settings.test_platform)


def _programs(environ: Mapping[str, str]) -> str:
    # every place comes from the environment: the dist's leak check refuses a fixed drive
    return environ.get(PROGRAM_FILES) or environ.get("ProgramW6432") or ""


def unity_fix(version: str, environ: Mapping[str, str]) -> str:
    """How to put a missing Editor right: the version, and the folder Unity Hub puts it under."""
    return t(Msg.UNITY_FIX, version=version, hub=str(Path(_programs(environ), *HUB_EDITOR)))


def editor_holds(game: Path) -> bool:
    """Whether an Editor has ``game`` open: its Temp/UnityLockfile is there and no one else can
    open it. One left by an Editor that crashed can be opened, and is not an open Editor."""
    lock = game / LOCKFILE
    if not lock.is_file():
        return False
    try:
        with lock.open("r+b"):
            return False
    except PermissionError:
        return True
    except OSError:
        return False


def editor_line(game: Path) -> Line:
    """doctor's line on an Editor that has the game open (△: D runs on copies)."""
    if editor_holds(game):
        seen = t(Msg.UNITY_OPEN_SEEN, path=str(game / LOCKFILE))
        return Line("warn", t(Msg.UNITY_OPEN_LABEL), seen, t(Msg.UNITY_OPEN_FIX))
    return Line("ok", t(Msg.UNITY_OPEN_LABEL), t(Msg.UNITY_OPEN_NOT))


def _read(file: Path) -> str | None:
    try:
        return file.read_text(encoding="utf-8")
    except OSError:
        return None


def framework_line(game: Path, executable: Path | None = None, *, add: bool = False) -> Line:
    """doctor's and setup's line, and D's check before anything runs, on Unity's Test
    Framework. With ``add`` (D's --add-test-framework, on for doctor and setup), a project
    without it whose Editor at ``executable`` ships one is no stop: D adds that one to its
    copies only, and the line says so (ADR-0161 addendum 33, 34)."""
    packages = game / "Packages"
    if has_test_framework(
        _read(packages / "manifest.json"), _read(packages / "packages-lock.json")
    ):
        return Line("ok", t(Msg.UNITY_TF_LABEL), t(Msg.UNITY_TF_OK))
    shipped = bundled_version(executable) if add and executable is not None else None
    if shipped is not None:
        return Line("ok", t(Msg.UNITY_TF_LABEL), t(Msg.UNITY_TF_ADDED, version=shipped))
    said = _read(game / "ProjectSettings" / "ProjectVersion.txt")
    unity6 = core_test_framework(editor_version(said) if said is not None else None)
    fix = t(Msg.UNITY_TF_FIX6) if unity6 else t(Msg.UNITY_TF_FIX)  # ADR-0161 addendum 16
    return Line("bad", t(Msg.UNITY_TF_LABEL), t(Msg.UNITY_TF_MISSING), fix)


def unity_lines(game: Path, environ: Mapping[str, str]) -> list[Line]:
    """doctor's lines for a Unity game: the Editor of its version, found or not."""
    try:
        project = load_unity_project(game, environ)
    except (ProjectError, DefinitionError) as error:
        return [Line("bad", "Unity", str(error).splitlines()[0], unity_fix("-", environ))]
    found = project.executable if project.executable.is_file() else None
    framework, editor = framework_line(game, found, add=True), editor_line(game)
    if found is None:
        missing = t(Msg.UNITY_MISSING, version=project.version, path=str(project.executable))
        return [
            Line("bad", "Unity", missing, unity_fix(project.version, environ)),
            framework,
            editor,
        ]
    seen = t(Msg.UNITY_SEEN, path=str(project.executable), version=project.version)
    note = Line("ok", t(Msg.UNITY_LICENCE_LABEL), t(Msg.UNITY_LICENCE_NOTE))
    return [Line("ok", "Unity", seen), note, framework, editor]


def meta_line(run: Callable[[Sequence[str]], tuple[int, str]], game: Path) -> Line | None:
    """doctor's line on the .meta files git tracks in the game's Assets; None when git cannot
    list them (git's own line says why)."""
    code, said = run(["git", "-C", str(game), "ls-files", "-z", "--", ASSETS])
    if code != 0:
        return None
    missing = missing_meta(name for name in said.split("\0") if name)
    if not missing:
        return Line("ok", t(Msg.UNITY_META_LABEL), t(Msg.UNITY_META_OK))
    names = ", ".join(missing[:3]) + (", ..." if len(missing) > 3 else "")
    return Line(
        "bad",
        t(Msg.UNITY_META_LABEL),
        t(Msg.UNITY_META_MISSING, count=len(missing), names=names),
        t(Msg.UNITY_META_FIX),
    )


__all__ = [
    "UNITY_ENV",
    "UnityProject",
    "editor_holds",
    "editor_line",
    "engine_of",
    "find_unity_project",
    "framework_line",
    "load_unity_project",
    "meta_line",
    "unity_fix",
    "unity_lines",
]
