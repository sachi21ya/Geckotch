"""LocalServerPort on the standard library's http.server (ADR-0090): 127.0.0.1 only.

A page another site shows could still send requests to 127.0.0.1, and a name that points at
127.0.0.1 (DNS rebinding) would carry another Host. So a request whose Host is not this
address and port is refused here, before the handler sees it.
"""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from core.ports_ui import Handler, Request, Response

ADDRESS = "127.0.0.1"
MAX_BODY = 64 * 1024  # the page sends "{}": anything large is not from it


class LocalServer:
    def __init__(self) -> None:
        self._server: ThreadingHTTPServer | None = None
        self._handler: Handler | None = None

    @property
    def address(self) -> tuple[str, int]:
        assert self._server is not None
        host, port = self._server.server_address[:2]
        return str(host), int(port)

    def bind(self, port: int) -> int:
        owner = self

        class _Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                self._answer(b"")

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length") or 0)
                if length > MAX_BODY:
                    self._send(Response(413, "text/plain", b"413"))
                    return
                self._answer(self.rfile.read(length) if length else b"")

            def do_DELETE(self) -> None:
                self._answer(b"")

            def _answer(self, body: bytes) -> None:
                _, served = owner.address
                allowed = {f"{ADDRESS}:{served}", f"localhost:{served}"}
                if self.headers.get("Host", "") not in allowed or owner._handler is None:
                    self._send(Response(403, "text/plain", b"403"))
                    return
                request = Request(self.command, self.path, dict(self.headers.items()), body)
                self._send(owner._handler(request))

            def _send(self, response: Response) -> None:
                self.send_response(response.status)
                self.send_header("Content-Type", response.content_type)
                self.send_header("Content-Length", str(len(response.body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("X-Frame-Options", "DENY")  # not to be shown inside another page
                self.end_headers()
                self.wfile.write(response.body)

            def log_message(self, format: str, *args: object) -> None:
                return  # the person's console stays quiet

        self._server = ThreadingHTTPServer((ADDRESS, port), _Handler)
        self._server.daemon_threads = True
        return self.address[1]

    def serve(self, handler: Handler) -> None:
        assert self._server is not None, "bind first"
        self._handler = handler
        self._server.serve_forever(poll_interval=0.5)

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
