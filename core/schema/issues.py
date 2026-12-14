"""Problems found in a definition file, located by line, column and YAML path."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from core.i18n import Msg, t

type Location = tuple[str | int, ...]


@dataclass(frozen=True)
class Position:
    line: int  # 1-based
    column: int  # 1-based


ROOT_POSITION = Position(1, 1)


def format_location(location: Location) -> str:
    """Render ("steps", 1, "action") as "steps[2].action".

    List numbers start at 1 because the readers are QA engineers, not programmers.
    """
    text = ""
    for part in location:
        if isinstance(part, int):
            text += f"[{part + 1}]"
        else:
            text += f".{part}" if text else part
    return text


@dataclass(frozen=True)
class DefinitionIssue:
    source: str
    line: int
    column: int
    path: str
    message: str

    def __str__(self) -> str:
        where = f"{self.source}:{self.line}:{self.column}"
        return f"{where} {self.path}: {self.message}" if self.path else f"{where} {self.message}"


def issue_at(source: str, position: Position, location: Location, message: str) -> DefinitionIssue:
    return DefinitionIssue(
        source, position.line, position.column, format_location(location), message
    )


class DefinitionError(Exception):
    """A definition could not be loaded. ``issues`` holds every problem, in file order."""

    def __init__(self, issues: Iterable[DefinitionIssue]) -> None:
        self.issues = tuple(
            sorted(issues, key=lambda issue: (issue.source, issue.line, issue.column))
        )
        if not self.issues:
            raise ValueError("DefinitionError needs at least one issue")
        sources = {issue.source for issue in self.issues}
        if len(sources) == 1:
            summary = t(
                Msg.DEFINITION_SUMMARY, source=self.issues[0].source, count=len(self.issues)
            )
        else:
            summary = t(Msg.DEFINITION_SUMMARY_FILES, files=len(sources), count=len(self.issues))
        super().__init__("\n".join([summary, *map(str, self.issues)]))
