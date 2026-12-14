"""NightPlay's own regression check on the web test game (spec 7.1-1, T0-9, ADR-0011).

Clean runs (no planted bug) must pass every test: a product bug there is a false
alarm, anything else short of a pass is instability (Q2). Each planted bug must be
reported as a product bug by at least one of the tests selftest.yaml names for it.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from core.i18n import Msg, t
from core.runner import RunSummary, TestReport
from core.schema import DefinitionError, issue_at
from core.schema.fields import Identifier
from core.schema.issues import ROOT_POSITION
from core.schema.pydantic_errors import translate_validation_error
from core.schema.yaml_source import parse_yaml
from core.verifier import Category, Status

# The seed of planted-bug runs; any value works, a fixed one makes them repeatable.
BUG_RUN_SEED = 1


class SelftestPlan(BaseModel):
    """selftest.yaml: for each planted bug, the tests that must report it."""

    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    bugs: dict[Identifier, Annotated[list[Identifier], Field(min_length=1)]]


def load_selftest_plan(text: str, source: str) -> SelftestPlan:
    document = parse_yaml(text, source)
    if not isinstance(document.data, dict):
        message = t(Msg.YAML_ROOT_NOT_MAPPING)
        raise DefinitionError([issue_at(source, ROOT_POSITION, (), message)])
    try:
        return SelftestPlan.model_validate(document.data)
    except ValidationError as error:
        raise DefinitionError(
            translate_validation_error(error, document, SelftestPlan, source)
        ) from None


class PopupMode(StrEnum):
    DEFAULT = "default"  # the game's own random delays, as players meet them
    FORCED = "forced"  # every popup at once, so that every test meets them


def clean_parameters(number: int) -> dict[str, str]:
    """Run N uses seed N; odd runs keep the default popups, even runs force them (Q3)."""
    parameters = {"seed": str(number)}
    if popup_mode(number) is PopupMode.FORCED:
        parameters |= {"popup_rate": "1", "popup_delay_ms": "0-0"}
    return parameters


def popup_mode(number: int) -> PopupMode:
    return PopupMode.FORCED if number % 2 == 0 else PopupMode.DEFAULT


def bug_parameters(bug: str) -> dict[str, str]:
    return {"bugs": bug, "seed": str(BUG_RUN_SEED)}


@dataclass(frozen=True)
class CleanRun:
    number: int
    summary: RunSummary

    @property
    def label(self) -> str:
        return f"clean-{self.number:02d}"


@dataclass(frozen=True)
class BugRun:
    bug: str
    summary: RunSummary

    @property
    def label(self) -> str:
        return f"bug-{self.bug}"


@dataclass(frozen=True)
class Finding:
    run: str
    report: TestReport


@dataclass(frozen=True)
class SelftestResult:
    clean: tuple[CleanRun, ...]
    bugs: tuple[BugRun, ...]
    false_alarms: tuple[Finding, ...]
    unstable: tuple[Finding, ...]
    detected: Mapping[str, tuple[str, ...]]  # bug -> tests that reported it as a product bug

    @property
    def clean_tests(self) -> int:
        return sum(len(run.summary.tests) for run in self.clean)

    @property
    def false_alarm_rate(self) -> float:
        return len(self.false_alarms) / self.clean_tests if self.clean_tests else 0.0

    @property
    def missed(self) -> tuple[str, ...]:
        return tuple(bug for bug, tests in self.detected.items() if not tests)

    @property
    def detection_rate(self) -> float:
        total = len(self.detected)
        return (total - len(self.missed)) / total if total else 0.0

    @property
    def accepted(self) -> bool:
        """Phase 0 acceptance: no false alarm, no instability, every bug detected."""
        return not self.false_alarms and not self.unstable and not self.missed


def unknown_tests(plan: SelftestPlan, test_ids: Sequence[str]) -> list[str]:
    known = set(test_ids)
    return sorted({test for tests in plan.bugs.values() for test in tests} - known)


def evaluate(
    clean: Sequence[CleanRun], bugs: Sequence[BugRun], plan: SelftestPlan
) -> SelftestResult:
    false_alarms, unstable = [], []
    for run in clean:
        for report in run.summary.tests:
            if _is_product_bug(report):
                false_alarms.append(Finding(run.label, report))
            elif report.outcome.status is not Status.PASSED:
                unstable.append(Finding(run.label, report))
    detected = {bug: () for bug in plan.bugs} | {
        run.bug: tuple(
            report.test_id
            for report in run.summary.tests
            if report.test_id in plan.bugs.get(run.bug, ()) and _is_product_bug(report)
        )
        for run in bugs
    }
    return SelftestResult(tuple(clean), tuple(bugs), tuple(false_alarms), tuple(unstable), detected)


def _is_product_bug(report: TestReport) -> bool:
    outcome = report.outcome
    return outcome.status is Status.FAILED and outcome.category is Category.PRODUCT_BUG
