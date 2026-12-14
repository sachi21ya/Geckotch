"""Load a whole project: nightplay.yaml, the interrupt dictionary and the tests (T0-6).

Each file is validated on its own first (T0-2); then the checks that need several
files run: unique ids, and interrupts that tests and nightplay.yaml refer to.
Every problem in every file is reported at once.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass

from core.i18n import Msg, t
from core.model import TextFile
from core.ports import DefinitionStorePort
from core.schema import (
    DefinitionError,
    DefinitionIssue,
    InterruptDefinition,
    ProjectConfig,
    TestDefinition,
    issue_at,
    load_interrupt_definition,
    load_project_config,
    load_test_definition,
    position_in,
)
from core.schema.issues import Location

DEFAULT_PROJECT = ProjectConfig.model_validate({"schema": "nightplay/project@1"})


@dataclass(frozen=True)
class Suite:
    project: ProjectConfig
    interrupts: Mapping[str, InterruptDefinition]
    tests: tuple[TestDefinition, ...]
    test_sources: Mapping[str, str]  # test id -> file name

    def allowed_interrupts(self, test: TestDefinition) -> frozenset[str]:
        """interrupts.always of nightplay.yaml plus the test's own interrupts (ADR-0006)."""
        return frozenset(self.project.interrupts.always) | frozenset(test.interrupts)

    @property
    def known_screens(self) -> frozenset[str]:
        """Screens named anywhere in the suite: the Phase 0 stand-in for a screen catalog (Q1)."""
        expects = [step.expect for test in self.tests for step in test.steps]
        for interrupt in self.interrupts.values():
            expects.append(interrupt.detect)
            expects.extend(step.expect for step in interrupt.dismiss)
        return frozenset(expect.screen for expect in expects if expect and expect.screen)


def load_suite(store: DefinitionStorePort) -> Suite:
    issues: list[DefinitionIssue] = []

    project_file = store.project_file()
    project = DEFAULT_PROJECT
    if project_file is not None:
        project = _load(load_project_config, project_file, issues) or DEFAULT_PROJECT

    interrupts, _, interrupts_complete = _load_unique(
        store.interrupt_files(), load_interrupt_definition, Msg.SUITE_DUPLICATE_INTERRUPT, issues
    )
    tests, test_files, _ = _load_unique(
        store.test_files(), load_test_definition, Msg.SUITE_DUPLICATE_TEST, issues
    )

    # A broken interrupt file would make every reference to it look unknown; its own
    # errors are already reported, so the reference check waits until it is fixed.
    if interrupts_complete:
        if project_file is not None:
            for index, name in enumerate(project.interrupts.always):
                if name not in interrupts:
                    location = ("interrupts", "always", index)
                    issues.append(_issue(project_file, location, Msg.SUITE_UNKNOWN_INTERRUPT, name))
        for test_id, test in tests.items():
            for index, name in enumerate(test.interrupts):
                if name not in interrupts:
                    file = test_files[test_id]
                    issues.append(
                        _issue(file, ("interrupts", index), Msg.SUITE_UNKNOWN_INTERRUPT, name)
                    )

    if issues:
        raise DefinitionError(issues)
    return Suite(
        project=project,
        interrupts=interrupts,
        tests=tuple(tests.values()),
        test_sources={test_id: file.name for test_id, file in test_files.items()},
    )


def _load_unique[D: (InterruptDefinition, TestDefinition)](
    files: list[TextFile],
    load: Callable[[str, str], D],
    duplicate: Msg,
    issues: list[DefinitionIssue],
) -> tuple[dict[str, D], dict[str, TextFile], bool]:
    """Load ``files`` keyed by id. The flag is False when any file failed to load."""
    loaded: dict[str, D] = {}
    sources: dict[str, TextFile] = {}
    complete = True
    for file in files:
        definition = _load(load, file, issues)
        if definition is None:
            complete = False
            continue
        if definition.id in loaded:
            other = sources[definition.id].name
            issues.append(_issue(file, ("id",), duplicate, definition.id, other=other))
            continue
        loaded[definition.id] = definition
        sources[definition.id] = file
    return loaded, sources, complete


def _load[D](
    load: Callable[[str, str], D], file: TextFile, issues: list[DefinitionIssue]
) -> D | None:
    try:
        return load(file.text, file.name)
    except DefinitionError as error:
        issues.extend(error.issues)
        return None


def _issue(
    file: TextFile, location: Location, message: Msg, value: str, **params: str
) -> DefinitionIssue:
    position = position_in(file.text, file.name, location)
    return issue_at(file.name, position, location, t(message, value=value, **params))
