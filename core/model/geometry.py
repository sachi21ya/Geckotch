"""Screen geometry in device pixels, origin at the top-left (ADR-0008)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Point:
    x: float
    y: float


@dataclass(frozen=True)
class Size:
    width: int
    height: int


@dataclass(frozen=True)
class Rect:
    x: float
    y: float
    width: float
    height: float

    def center(self) -> Point:
        return Point(self.x + self.width / 2, self.y + self.height / 2)

    def contains(self, point: Point) -> bool:
        """True when ``point`` lies inside; the right and bottom edges are outside."""
        return self.x <= point.x < self.x + self.width and self.y <= point.y < self.y + self.height
