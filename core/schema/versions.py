"""The schema header "nightplay/<kind>@<version>" and automatic migration (spec 5.2, 7.1-5).

Every definition names its kind and version. Older versions are upgraded one version at
a time before validation, so old files keep working after the format changes.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum

from core.i18n import Msg, t
from core.schema.yaml_source import YamlMapping

_SCHEMA_REF = re.compile(r"nightplay/(?P<kind>[a-z_]+)@(?P<version>[0-9]+)")


class DocumentKind(StrEnum):
    TEST = "test"
    INTERRUPT = "interrupt"
    PROJECT = "project"
    SCENARIO = "scenario"

    @property
    def label(self) -> str:
        return t(_KIND_LABELS[self])


_KIND_LABELS = {
    DocumentKind.TEST: Msg.KIND_TEST,
    DocumentKind.INTERRUPT: Msg.KIND_INTERRUPT,
    DocumentKind.PROJECT: Msg.KIND_PROJECT,
    DocumentKind.SCENARIO: Msg.KIND_SCENARIO,
}

# Upgrades a document from version N to N + 1. The registry rewrites "schema" itself.
type Migration = Callable[[YamlMapping], YamlMapping]


def schema_ref(kind: DocumentKind, version: int) -> str:
    return f"nightplay/{kind.value}@{version}"


class SchemaHeaderError(Exception):
    """The schema header is missing or wrong, or the document cannot be brought up to date."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


@dataclass(frozen=True)
class SchemaRegistry:
    current: Mapping[DocumentKind, int]
    migrations: Mapping[tuple[DocumentKind, int], Migration] = field(default_factory=dict)

    def read_version(self, data: YamlMapping, expected: DocumentKind) -> int:
        example = schema_ref(expected, self.current[expected])
        if "schema" not in data:
            raise SchemaHeaderError(t(Msg.SCHEMA_MISSING, example=example))
        raw = data["schema"]
        match = _SCHEMA_REF.fullmatch(raw) if isinstance(raw, str) else None
        if match is None:
            raise SchemaHeaderError(t(Msg.SCHEMA_INVALID, example=example))
        try:
            kind = DocumentKind(match["kind"])
        except ValueError:
            kinds = ", ".join(kind.value for kind in DocumentKind)
            raise SchemaHeaderError(
                t(Msg.SCHEMA_UNKNOWN_KIND, kind=match["kind"], kinds=kinds)
            ) from None
        if kind is not expected:
            raise SchemaHeaderError(
                t(Msg.SCHEMA_WRONG_KIND, actual=kind.label, expected=expected.label)
            )
        version = int(match["version"])
        if version > self.current[kind]:
            raise SchemaHeaderError(t(Msg.SCHEMA_TOO_NEW, schema=raw, current=self.current[kind]))
        return version

    def upgrade(self, data: YamlMapping, kind: DocumentKind, version: int) -> YamlMapping:
        current = self.current[kind]
        while version < current:
            migration = self.migrations.get((kind, version))
            if migration is None:
                message = t(
                    Msg.SCHEMA_NO_MIGRATION, schema=schema_ref(kind, version), current=current
                )
                raise SchemaHeaderError(message)
            version += 1
            data = {**migration(data), "schema": schema_ref(kind, version)}
        return data


SCHEMA_REGISTRY = SchemaRegistry(
    current={
        DocumentKind.TEST: 1,
        DocumentKind.INTERRUPT: 1,
        DocumentKind.PROJECT: 1,
        DocumentKind.SCENARIO: 1,
    }
)
