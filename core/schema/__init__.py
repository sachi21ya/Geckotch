"""Test definition schema and YAML loading (spec 5, T0-2)."""

from core.schema.documents import (
    Assert,
    FixtureCommand,
    InterruptDefinition,
    InterruptSettings,
    LogAssert,
    LogSettings,
    ProjectConfig,
    Source,
    TestDefinition,
    Timeouts,
)
from core.schema.godot import GodotSettings, ScreenThresholds
from core.schema.issues import DefinitionError, DefinitionIssue, Position, issue_at
from core.schema.loader import (
    load_interrupt_definition,
    load_project_config,
    load_scenario_definition,
    load_test_definition,
)
from core.schema.scenario import InputEvent, ScenarioDefinition, ScenarioStep, Until
from core.schema.steps import Expect, StateCondition, Step, Target
from core.schema.ui_path import UiPath, UiPathSegment, UiPathSyntaxError, parse_ui_path
from core.schema.versions import SCHEMA_REGISTRY, DocumentKind, Migration, SchemaRegistry
from core.schema.yaml_source import YamlMapping, YamlValue, position_in

__all__ = [
    "SCHEMA_REGISTRY",
    "Assert",
    "DefinitionError",
    "DefinitionIssue",
    "DocumentKind",
    "Expect",
    "FixtureCommand",
    "GodotSettings",
    "InputEvent",
    "InterruptDefinition",
    "InterruptSettings",
    "LogAssert",
    "LogSettings",
    "Migration",
    "Position",
    "ProjectConfig",
    "ScenarioDefinition",
    "ScenarioStep",
    "SchemaRegistry",
    "ScreenThresholds",
    "Source",
    "StateCondition",
    "Step",
    "Target",
    "TestDefinition",
    "Timeouts",
    "UiPath",
    "UiPathSegment",
    "UiPathSyntaxError",
    "Until",
    "YamlMapping",
    "YamlValue",
    "issue_at",
    "load_interrupt_definition",
    "load_project_config",
    "load_scenario_definition",
    "load_test_definition",
    "parse_ui_path",
    "position_in",
]
