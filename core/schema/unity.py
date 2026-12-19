"""The optional unity section of nightplay.yaml (ADR-0161): a Unity game's D runs on the
Unity Test Framework, in Unity's batch mode. Godot stays the default engine."""

from __future__ import annotations

from typing import Literal

from core.schema.fields import NonEmptyStr
from core.schema.steps import DefinitionModel

Engine = Literal["godot", "unity"]
TestPlatform = Literal["EditMode", "PlayMode"]


class UnitySettings(DefinitionModel):
    """Where the Unity project is and which Editor runs it."""

    # The folder with Assets/ and ProjectSettings/, relative to nightplay.yaml
    project: NonEmptyStr = ".."
    # Unity.exe; NIGHTPLAY_UNITY overrides it. None: Unity Hub's Editor of the project's version
    executable: NonEmptyStr | None = None
    # The tests' platform: EditMode needs no Play loop and is the faster one (ADR-0161)
    test_platform: TestPlatform = "EditMode"
