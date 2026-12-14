"""ProbePort speaking probe protocol v1 over a pluggable transport (ADR-0009)."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from datetime import datetime

from pydantic import BaseModel, ValidationError

from adapters.probe_protocol.messages import (
    CommandListResult,
    CommandRunResult,
    EmptyResult,
    Envelope,
    HelloResult,
    HitTestResult,
    StateResult,
    WireError,
    WireNode,
)
from core.model import CommandInfo, JsonValue, Point, ProbeInfo, Rect, UiNode
from core.ports import ProbeCommandError, ProbeUnavailableError

# Sends one request and returns the raw response: a JSON-like object, or None when no
# probe answered. Raises ProbeUnavailableError when the probe cannot be reached.
type Transport = Callable[[str, Mapping[str, JsonValue]], object]

# Errors caused by what the test asked for, not by a broken environment (ADR-0009).
_COMMAND_ERROR_CODES = frozenset({1001, 1002, -32602})
_MAX_DETAILS = 3


class ProtocolProbe:
    def __init__(self, transport: Transport) -> None:
        self._transport = transport

    def hello(self) -> ProbeInfo:
        result = self._call("hello", {}, HelloResult)
        return ProbeInfo(result.protocol_version, result.app_name, result.app_version)

    def ui_tree(self) -> UiNode:
        return _to_ui_node(self._call("ui.tree", {}, WireNode))

    def hit_test(self, point: Point) -> tuple[str, ...]:
        return tuple(self._call("ui.hit_test", {"x": point.x, "y": point.y}, HitTestResult).path)

    def read_state(self, paths: Sequence[str]) -> dict[str, JsonValue]:
        return dict(self._call("state.get", {"paths": list(paths)}, StateResult).values)

    def list_commands(self) -> list[CommandInfo]:
        result = self._call("command.list", {}, CommandListResult)
        return [CommandInfo(command.name, command.description) for command in result.commands]

    def run_command(self, name: str, args: Mapping[str, JsonValue]) -> JsonValue:
        params: dict[str, JsonValue] = {"name": name, "args": dict(args)}
        return self._call("command.run", params, CommandRunResult).result

    def freeze_time(self, at: datetime) -> None:
        if at.tzinfo is None:
            raise ValueError("freeze_time needs a timezone-aware datetime")
        self._call("time.freeze", {"at": at.isoformat()}, EmptyResult)

    def seed_rng(self, seed: int) -> None:
        self._call("rng.seed", {"seed": seed}, EmptyResult)

    def _call[M: BaseModel](
        self, method: str, params: Mapping[str, JsonValue], model: type[M]
    ) -> M:
        raw = self._transport(method, params)
        if raw is None:
            raise ProbeUnavailableError(f"{method}: the probe is not ready")
        try:
            envelope = Envelope.model_validate(raw)
        except ValidationError as error:
            raise ProbeUnavailableError(
                f"{method}: malformed response: {_details(error)}"
            ) from None
        if envelope.error is not None:
            raise _classify(method, envelope.error)
        try:
            return model.model_validate(envelope.result)
        except ValidationError as error:
            raise ProbeUnavailableError(f"{method}: malformed result: {_details(error)}") from None


def _classify(method: str, error: WireError) -> Exception:
    text = f"{method}: {error.message} (code {error.code})"
    if error.code in _COMMAND_ERROR_CODES:
        return ProbeCommandError(text)
    return ProbeUnavailableError(text)


def _details(error: ValidationError) -> str:
    parts = []
    for detail in error.errors(include_url=False)[:_MAX_DETAILS]:
        location = ".".join(str(part) for part in detail["loc"])
        parts.append(f"{location}: {detail['msg']}" if location else str(detail["msg"]))
    return "; ".join(parts)


def _to_ui_node(node: WireNode) -> UiNode:
    bounds = node.bounds
    return UiNode(
        node_id=node.id,
        name=node.name,
        text=node.text,
        attributes=dict(node.attributes),
        bounds=None if bounds is None else Rect(bounds.x, bounds.y, bounds.width, bounds.height),
        visible=node.visible,
        children=tuple(_to_ui_node(child) for child in node.children),
    )
