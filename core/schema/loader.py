"""Load test, interrupt, scenario and project definitions from YAML text (T0-2).

core does not read files: the caller passes the text and a source name for messages.
Loading runs in this order, and stops at the first stage that finds problems:

1. secrets in the raw text (comments included)
2. YAML syntax and the plain-data rules of yaml_source
3. secrets in the parsed data
4. the schema header, then migration of older versions
5. the pydantic models
"""

from __future__ import annotations

from pydantic import BaseModel, ValidationError

from core.i18n import Msg, t
from core.schema.documents import InterruptDefinition, ProjectConfig, TestDefinition
from core.schema.issues import ROOT_POSITION, DefinitionError, Location, issue_at
from core.schema.pydantic_errors import translate_validation_error
from core.schema.scenario import ScenarioDefinition
from core.schema.secrets import (
    KeyScope,
    SecretFinding,
    find_secrets_in_data,
    find_secrets_in_text,
)
from core.schema.versions import (
    SCHEMA_REGISTRY,
    DocumentKind,
    SchemaHeaderError,
    SchemaRegistry,
)
from core.schema.yaml_source import YamlDocument, parse_yaml

_SCHEMA: Location = ("schema",)


def load_test_definition(
    text: str, source: str, *, registry: SchemaRegistry = SCHEMA_REGISTRY
) -> TestDefinition:
    return _load(text, source, DocumentKind.TEST, TestDefinition, _in_fixture_args, registry)


def load_interrupt_definition(
    text: str, source: str, *, registry: SchemaRegistry = SCHEMA_REGISTRY
) -> InterruptDefinition:
    return _load(text, source, DocumentKind.INTERRUPT, InterruptDefinition, _nowhere, registry)


def load_project_config(
    text: str, source: str, *, registry: SchemaRegistry = SCHEMA_REGISTRY
) -> ProjectConfig:
    return _load(text, source, DocumentKind.PROJECT, ProjectConfig, _everywhere, registry)


def load_scenario_definition(
    text: str, source: str, *, registry: SchemaRegistry = SCHEMA_REGISTRY
) -> ScenarioDefinition:
    return _load(
        text, source, DocumentKind.SCENARIO, ScenarioDefinition, _in_fixture_args, registry
    )


# Where key names such as "token" count as secrets (B10). Game state often has keys
# like "token", so test definitions check only the free-form fixture args.
def _in_fixture_args(location: Location) -> bool:
    return len(location) >= 4 and location[0] == "fixture" and location[2] == "args"


def _nowhere(location: Location) -> bool:
    return False


def _everywhere(location: Location) -> bool:
    return True


def _load[M: BaseModel](
    text: str,
    source: str,
    kind: DocumentKind,
    model: type[M],
    secret_key_scope: KeyScope,
    registry: SchemaRegistry,
) -> M:
    in_text = find_secrets_in_text(text)
    if in_text:
        raise _secret_error(in_text, source, None)

    document = parse_yaml(text, source)
    data = document.data
    if not isinstance(data, dict):
        message = t(Msg.YAML_ROOT_NOT_MAPPING)
        raise DefinitionError([issue_at(source, ROOT_POSITION, (), message)])

    in_data = find_secrets_in_data(data, secret_key_scope)
    if in_data:
        raise _secret_error(in_data, source, document)

    try:
        version = registry.read_version(data, kind)
        data = registry.upgrade(data, kind, version)
    except SchemaHeaderError as error:
        position = document.position_of(_SCHEMA)
        raise DefinitionError([issue_at(source, position, _SCHEMA, error.message)]) from None

    try:
        return model.model_validate(data)
    except ValidationError as error:
        issues = translate_validation_error(error, document, model, source)
        raise DefinitionError(issues) from None


def _secret_error(
    findings: list[SecretFinding], source: str, document: YamlDocument | None
) -> DefinitionError:
    issues = []
    for finding in findings:
        position = finding.position
        if position is None:
            assert document is not None, "data findings always come with a document"
            position = document.position_of(finding.location, prefer_key=finding.on_key)
        issues.append(issue_at(source, position, finding.location, finding.message))
    return DefinitionError(issues)
