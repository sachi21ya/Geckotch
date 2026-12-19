"""Where D's tests live and how they run, per engine (ADR-0161 addendum 1).

Godot's is what D was measured with: ``ai_tests/`` beside project.godot, the helper
np_observe.gd in it, the writer's own runner ``run.gd``, Godot's import cache ``.godot``.
Unity's: ``Assets/Editor/GeckotchAiTests/``, an Editor folder with no asmdef (its tests can
read Assembly-CSharp and Assembly-CSharp-Editor; a test with an asmdef cannot read
Assembly-CSharp), the helper Observe.cs in it (so the folder alone carries everything to the
other version, as ``ai_tests/`` does), no runner (the Unity Test Framework runs them), and
Unity's cache ``Library``.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TEMPLATES = Path(__file__).parent / "templates"


@dataclass(frozen=True)
class Layout:
    engine: str  # godot, unity
    tests: str  # the tests' folder in the project
    suffix: str  # of a test file
    helper: Path  # copied into the tests' folder; not a test
    request: Path  # D's request to the writer
    script: str  # what VersionPort.run is given (Godot's runner; nothing for Unity)
    runner: str  # the file the writer must write beside its tests ("": none)
    cache: str  # the engine's import cache in the project: there once imported
    project_file: str  # what makes a folder a project, as said when there is none or two

    def written(self, folder: Path) -> list[str]:
        """The test files in ``folder`` (the helper is not one), sorted."""
        return sorted(p.name for p in folder.glob(f"*{self.suffix}") if p.name != self.helper.name)


GODOT = Layout(
    engine="godot",
    tests="ai_tests",
    suffix=".gd",
    helper=ROOT / "godot_addon" / "observe" / "np_observe.gd",
    request=TEMPLATES / "writer-diff.md",  # prompt-diff4, sha1 829a1a78
    script="res://ai_tests/run.gd",
    runner="run.gd",
    cache=".godot",
    project_file="project.godot",
)
UNITY = Layout(
    engine="unity",
    tests="Assets/Editor/GeckotchAiTests",
    suffix=".cs",
    helper=ROOT / "unity_package" / "com.geckotch.observe" / "Runtime" / "Observe.cs",
    request=TEMPLATES / "writer-diff-unity.md",
    script="",
    runner="",
    cache="Library",
    project_file="ProjectSettings/ProjectVersion.txt",
)
LAYOUTS = {layout.engine: layout for layout in (GODOT, UNITY)}


def layout_of(engine: str) -> Layout:
    """The layout of ``engine``; Godot's for any other name (what every older record meant)."""
    return LAYOUTS.get(engine, GODOT)
