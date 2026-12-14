"""AiTestsPort and VersionPort backed by Godot (ADR-0066, ADR-0083)."""

from adapters.tests_ai.runner import GodotAiTests
from adapters.tests_ai.version import GodotVersions

__all__ = ["GodotAiTests", "GodotVersions"]
