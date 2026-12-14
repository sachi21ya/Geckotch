"""Render values and conditions for the Japanese messages of verdicts."""

from __future__ import annotations

import json

from core.conditions import MISSING, Reading
from core.i18n import Msg, t
from core.model import Phase
from core.schema import StateCondition

_OPS = {
    "equals": Msg.OP_EQUALS,
    "not_equals": Msg.OP_NOT_EQUALS,
    "increased_by": Msg.OP_INCREASED_BY,
    "decreased_by": Msg.OP_DECREASED_BY,
    "gt": Msg.OP_GT,
    "gte": Msg.OP_GTE,
    "lt": Msg.OP_LT,
    "lte": Msg.OP_LTE,
    "exists": Msg.OP_EXISTS,
}
_PHASES = {
    Phase.LAUNCH: Msg.PHASE_LAUNCH,
    Phase.FIXTURE: Msg.PHASE_FIXTURE,
    Phase.STEPS: Msg.PHASE_STEPS,
}


def show(value: Reading) -> str:
    """A value as the report shows it: 900, gem, true, or the "no value" message."""
    if value is MISSING:
        return t(Msg.VALUE_NONE)
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False)


def describe_condition(condition: StateCondition) -> str:
    return t(_OPS[condition.op], value=show(condition.value))


def phase_label(phase: Phase) -> str:
    return t(_PHASES[phase])


def where_label(where: str) -> str:
    """Where a log or failure happened: a phase, the finish, or a step id."""
    if where in (Phase.LAUNCH.value, Phase.FIXTURE.value):
        return phase_label(Phase(where))
    if where == "finish":
        return t(Msg.WHERE_FINISH)
    return t(Msg.WHERE_STEP, step=where)
