"""The exception that carries a failure out of a step, or out of launch and fixture."""

from __future__ import annotations

from collections.abc import Mapping

from core.model import FailureKind, JsonValue, Phase


class StepFailedError(Exception):
    def __init__(
        self,
        kind: FailureKind,
        detail: str,
        *,
        phase: Phase = Phase.STEPS,
        screen: str | None = None,
        data: Mapping[str, JsonValue] | None = None,
    ) -> None:
        super().__init__(detail)
        self.kind = kind
        self.detail = detail
        self.phase = phase
        self.screen = screen
        self.data = dict(data or {})
