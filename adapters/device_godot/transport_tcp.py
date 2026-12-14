"""Probe protocol over 127.0.0.1 TCP, one JSON-RPC 2.0 message per line (ADR-0014).

Plugs into ProtocolProbe as its Transport. Waiting for the game to listen polls with
ClockPort.sleep; there is no fixed sleep.
"""

from __future__ import annotations

import itertools
import json
import socket
from collections.abc import Callable, Mapping

from core.model import JsonValue
from core.ports import ClockPort, ProbeUnavailableError

HOST = "127.0.0.1"
_POLL_S = 0.05
_LINE_LIMIT = 16 * 1024 * 1024


class ResponseTimeoutError(ProbeUnavailableError):
    """The game accepted the request but did not answer in time."""


class TcpTransport:
    def __init__(
        self,
        port: int,
        clock: ClockPort,
        *,
        response_timeout_s: float,
        method_timeouts: Mapping[str, float] | None = None,
    ) -> None:
        self._port = port
        self._clock = clock
        self._timeout = response_timeout_s
        # Methods that may legitimately take longer than one frame step, such as a
        # game command that plays earlier nights to reach a checkpoint (G7, ADR-0014).
        self._method_timeouts = dict(method_timeouts or {})
        self._socket: socket.socket | None = None
        self._buffer = b""
        self._ids = itertools.count(1)

    def connect(
        self, deadline_s: float, *, still_starting: Callable[[], bool] | None = None
    ) -> None:
        """Connect, retrying until the game listens or ``deadline_s`` passes."""
        end = self._clock.monotonic() + deadline_s
        last: OSError | None = None
        while self._clock.monotonic() < end:
            if still_starting is not None and not still_starting():
                break
            try:
                self._socket = socket.create_connection((HOST, self._port), timeout=self._timeout)
                self._socket.settimeout(self._timeout)
                self._socket.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                return
            except OSError as error:
                last = error
                self._clock.sleep(_POLL_S)
        raise ProbeUnavailableError(f"could not connect to {HOST}:{self._port}: {last}")

    def close(self) -> None:
        if self._socket is not None:
            try:
                self._socket.close()
            finally:
                self._socket = None

    def __call__(self, method: str, params: Mapping[str, JsonValue]) -> object:
        if self._socket is None:
            raise ProbeUnavailableError(f"{method}: not connected")
        request_id = next(self._ids)
        message = {"jsonrpc": "2.0", "id": request_id, "method": method, "params": dict(params)}
        timeout = self._method_timeouts.get(method, self._timeout)
        try:
            self._socket.settimeout(timeout)
            self._socket.sendall(json.dumps(message, ensure_ascii=False).encode() + b"\n")
            while True:
                reply = json.loads(self._read_line(method))
                if isinstance(reply, dict) and reply.get("id") == request_id:
                    return reply
        except TimeoutError:
            raise ResponseTimeoutError(f"{method}: no answer within {timeout:g} s") from None
        except (OSError, ValueError) as error:
            raise ProbeUnavailableError(f"{method}: {error}") from None

    def _read_line(self, method: str) -> bytes:
        assert self._socket is not None
        while b"\n" not in self._buffer:
            chunk = self._socket.recv(65536)
            if not chunk:
                raise ConnectionError("the game closed the connection")
            self._buffer += chunk
            if len(self._buffer) > _LINE_LIMIT:
                raise ValueError(f"{method}: response longer than {_LINE_LIMIT} bytes")
        line, self._buffer = self._buffer.split(b"\n", 1)
        return line
