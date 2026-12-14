"""One look at the game per poll: its UI tree and the state values a wait needs."""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass

from core.conditions import MISSING, Reading, condition_holds
from core.executor.locate import match_text, match_ui_path
from core.model import SCREEN_STATE_PATH, JsonValue, UiNode
from core.ports import ProbePort
from core.schema import Expect, parse_ui_path


@dataclass(frozen=True)
class Snapshot:
    tree: UiNode
    state: Mapping[str, JsonValue]

    @property
    def screen(self) -> str | None:
        value = self.state.get(SCREEN_STATE_PATH)
        return value if isinstance(value, str) else None

    def reading(self, path: str) -> Reading:
        return self.state.get(path, MISSING)


def take_snapshot(probe: ProbePort, paths: Collection[str]) -> Snapshot:
    tree = probe.ui_tree()
    state = probe.read_state(sorted({SCREEN_STATE_PATH, *paths}))
    return Snapshot(tree, state)


def state_paths(expect: Expect | None) -> set[str]:
    return {expect.state.path} if expect is not None and expect.state is not None else set()


def unmet_expectations(
    expect: Expect, snapshot: Snapshot, baseline: Mapping[str, Reading]
) -> list[str]:
    """Return the parts of ``expect`` that do not hold yet: "screen", "ui", "text", "state"."""
    unmet = []
    if expect.screen is not None and snapshot.screen != expect.screen:
        unmet.append("screen")
    if expect.ui is not None and not match_ui_path(snapshot.tree, parse_ui_path(expect.ui)):
        unmet.append("ui")
    if expect.text is not None and not match_text(snapshot.tree, expect.text):
        unmet.append("text")
    if expect.state is not None:
        path = expect.state.path
        if not condition_holds(expect.state, snapshot.reading(path), baseline.get(path, MISSING)):
            unmet.append("state")
    return unmet
