"""Shape a run summary into plain values for the report template.

The template only lays things out; ordering, grouping and labels are decided here
(Q5 of T0-8): failures by category, then flaky tests, repair candidates, and passes.
"""

from __future__ import annotations

from typing import Any

from core.model import StepResult
from core.recorder import StepEvidence
from core.runner import AttemptReport, RunSummary, TestReport
from core.verifier import Category, Status

FAILURE_ORDER = (
    Category.PRODUCT_BUG,
    Category.TEST_BROKEN,
    Category.NEEDS_REVIEW,
    Category.ENVIRONMENT,
)

type View = dict[str, Any]


def build_view(summary: RunSummary) -> View:
    tests = list(summary.tests)
    failed = [report for report in tests if report.outcome.status is Status.FAILED]
    groups = []
    for category in FAILURE_ORDER:
        members = [report for report in failed if report.outcome.category is category]
        if members:
            groups.append(
                {
                    "key": category.value,
                    "label": category.label,
                    "tests": [_test(r) for r in members],
                }
            )
    counts = summary.counts()
    return {
        "run": {
            "id": summary.run_id,
            "started": summary.started_at.astimezone().strftime("%Y-%m-%d %H:%M:%S"),
            "duration": f"{summary.duration_s:.1f}",
            "target": summary.target,
            "parameters": [f"{key}={value}" for key, value in sorted(summary.parameters.items())],
        },
        "counts": {
            "total": len(tests),
            "passed": counts.get(Status.PASSED.value, 0),
            "flaky": counts.get(Status.FLAKY.value, 0),
            "categories": [
                {
                    "key": category.value,
                    "label": category.label,
                    "count": counts.get(category.value, 0),
                }
                for category in FAILURE_ORDER
            ],
        },
        "groups": groups,
        "flaky": [_test(report) for report in tests if report.outcome.status is Status.FLAKY],
        "heal": [
            {
                "test_id": report.test_id,
                "step_id": candidate.step_id,
                "used": candidate.used.value,
                "suggested": candidate.suggested_ui or "",
            }
            for report in tests
            for candidate in report.attempts[-1].verdict.heal
        ],
        "passed": [_test(report) for report in tests if report.outcome.status is Status.PASSED],
    }


def _test(report: TestReport) -> View:
    outcome = report.outcome
    return {
        "id": report.test_id,
        "title": report.title,
        "source": report.source,
        "tags": list(report.tags),
        "status": outcome.status.value,
        "category": outcome.category.label if outcome.category is not None else "",
        "confidence": outcome.confidence.label if outcome.confidence is not None else "",
        "reasons": list(outcome.reasons),
        "suggestions": list(outcome.suggestions),
        "duration": f"{report.duration_s:.1f}",
        "attempts": [_attempt(attempt) for attempt in report.attempts],
    }


def _attempt(attempt: AttemptReport) -> View:
    verdict, record, result = attempt.verdict, attempt.record, attempt.result
    evidence = {item.step_id: item for item in record.steps}
    return {
        "number": attempt.number,
        "passed": verdict.passed,
        "category": verdict.category.label if verdict.category is not None else "",
        "reasons": list(verdict.reasons),
        "steps": [
            _step(index, step, evidence.get(step.step_id))
            for index, step in enumerate(result.steps, start=1)
        ],
        "logs": [
            {"where": log.where, "level": log.entry.level.value, "message": log.entry.message}
            for log in result.logs
        ],
        "video": record.video.key if record.video is not None else None,
        "result_json": record.result.key if record.result is not None else None,
        "problems": list(record.problems),
    }


def _step(index: int, step: StepResult, evidence: StepEvidence | None) -> View:
    return {
        "index": index,
        "id": step.step_id,
        "intent": step.intent,
        "action": step.action,
        "passed": step.passed,
        "strategy": step.strategy.value if step.strategy is not None else "",
        "interrupts": ", ".join(step.interrupts),
        "screen_before": step.screen_before or "",
        "screen_after": step.screen_after or "",
        "duration": f"{step.duration_s:.2f}",
        "failure": step.failure.kind.value if step.failure is not None else "",
        "before": evidence.before.key if evidence and evidence.before else None,
        "after": evidence.after.key if evidence and evidence.after else None,
    }
