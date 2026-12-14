"""The game's UI tree as reported by the probe."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field

from core.model.geometry import Rect


@dataclass(frozen=True)
class UiNode:
    """One UI element. ``node_id`` is unique within one tree and stable while it is shown."""

    node_id: str
    name: str
    text: str | None = None
    attributes: Mapping[str, str] = field(default_factory=dict)
    bounds: Rect | None = None  # None when the element has no area on screen
    visible: bool = True
    children: tuple[UiNode, ...] = ()

    def walk(self) -> Iterator[UiNode]:
        """Yield this node and its descendants, parents before children."""
        yield self
        for child in self.children:
            yield from child.walk()
