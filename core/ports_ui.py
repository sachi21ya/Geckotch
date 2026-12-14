"""Ports of the ``nightplay ui`` page (ADR-0090): a server on this computer only, the browser."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class Request:
    method: str
    path: str  # with its query, as asked
    headers: Mapping[str, str]  # names as sent; looked up without case
    body: bytes

    def header(self, name: str) -> str:
        wanted = name.lower()
        return next((v for k, v in self.headers.items() if k.lower() == wanted), "")


@dataclass(frozen=True)
class Response:
    status: int
    content_type: str
    body: bytes


Handler = Callable[[Request], Response]


class LocalServerPort(Protocol):
    """Serves a handler on 127.0.0.1 only; nothing from another computer reaches it."""

    def bind(self, port: int) -> int:
        """Take ``port`` on 127.0.0.1 (0: any free one) and say which. Raises OSError."""
        ...

    def serve(self, handler: Handler) -> None:
        """Answer requests until stopped (Ctrl+C or ``stop``). A request whose Host is not
        this address is refused before the handler sees it."""
        ...

    def stop(self) -> None: ...


class BrowserPort(Protocol):
    def open(self, url: str) -> bool:
        """Open ``url`` in the person's default browser. False when none could be opened."""
        ...
