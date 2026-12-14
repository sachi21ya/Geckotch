"""DevicePort over a Playwright browser page, and the transport the probe uses."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from contextlib import suppress
from datetime import UTC, datetime
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from playwright.sync_api import Browser, BrowserContext, ConsoleMessage, Page, ViewportSize
from playwright.sync_api import Error as PlaywrightError

from core.model import (
    AppState,
    JsonValue,
    LaunchOptions,
    LogEntry,
    LogLevel,
    Point,
    Screenshot,
    Size,
)
from core.ports import DeviceUnavailableError, ProbeUnavailableError

DEFAULT_VIEWPORT = Size(360, 640)

_CONSOLE_LEVELS = {
    "error": LogLevel.ERROR,
    "assert": LogLevel.ERROR,
    "warning": LogLevel.WARNING,
    "debug": LogLevel.DEBUG,
}
_SWIPE_STEPS = 10
_PROBE_CALL = """([method, params]) =>
    window.nightplay && window.nightplay.ready ? window.nightplay.call(method, params) : null"""


def with_parameters(url: str, parameters: Mapping[str, str]) -> str:
    """Add ``parameters`` to the query of ``url``, replacing keys that are already there."""
    parts = urlsplit(url)
    query = dict(parse_qsl(parts.query, keep_blank_values=True))
    query.update(parameters)
    return urlunsplit(parts._replace(query=urlencode(query)))


class WebDevice:
    """The web game in a browser tab, driven with the mouse and keyboard like a player.

    Every launch opens a new browser context, so no cookie, storage or page state
    survives from the previous launch.
    """

    def __init__(self, browser: Browser, url: str, viewport: Size = DEFAULT_VIEWPORT) -> None:
        self._browser = browser
        self._url = url
        self._viewport = viewport
        self._context: BrowserContext | None = None
        self._page: Page | None = None
        self._crashed = False
        self._logs: list[LogEntry] = []

    # --- lifecycle --------------------------------------------------------------------

    def launch_app(self, options: LaunchOptions) -> None:
        self.close_app()
        size: ViewportSize = {"width": self._viewport.width, "height": self._viewport.height}
        try:
            self._context = self._browser.new_context(viewport=size)
            page = self._context.new_page()
            page.on("console", self._on_console)
            page.on("pageerror", self._on_page_error)
            page.on("crash", self._on_crash)
            self._page = page
            page.goto(with_parameters(self._url, options.parameters), wait_until="load")
        except PlaywrightError as error:
            raise DeviceUnavailableError(f"cannot launch the web game: {error}") from error

    def close_app(self) -> None:
        context, self._context, self._page = self._context, None, None
        self._crashed = False
        self._logs = []
        if context is not None:
            with suppress(PlaywrightError):  # the browser is already gone
                context.close()

    def app_state(self) -> AppState:
        if self._page is None:
            return AppState.STOPPED
        return AppState.CRASHED if self._crashed else AppState.RUNNING

    def running_page(self) -> Page | None:
        return self._page if self.app_state() is AppState.RUNNING else None

    # --- input ------------------------------------------------------------------------

    def screen_size(self) -> Size:
        return self._viewport

    def tap(self, point: Point) -> None:
        self._act(lambda page: page.mouse.click(point.x, point.y))

    def input_text(self, text: str) -> None:
        self._act(lambda page: page.keyboard.type(text))

    def swipe(self, start: Point, end: Point) -> None:
        def drag(page: Page) -> None:
            page.mouse.move(start.x, start.y)
            page.mouse.down()
            page.mouse.move(end.x, end.y, steps=_SWIPE_STEPS)
            page.mouse.up()

        self._act(drag)

    def back(self) -> None:
        self._act(lambda page: page.go_back(wait_until="commit"))

    def _act(self, action: Callable[[Page], object]) -> None:
        """Run ``action`` on the page. Like a tap on a phone's home screen, input sent
        while the app is not running goes nowhere."""
        page = self.running_page()
        if page is None:
            return
        try:
            action(page)
        except PlaywrightError as error:
            raise DeviceUnavailableError(f"the browser failed: {error}") from error

    # --- output -----------------------------------------------------------------------

    def screenshot(self) -> Screenshot:
        page = self.running_page()
        if page is None:
            raise DeviceUnavailableError("cannot take a screenshot: the web game is not running")
        try:
            return Screenshot(page.screenshot(type="png"), self._viewport)
        except PlaywrightError as error:
            raise DeviceUnavailableError(f"cannot take a screenshot: {error}") from error

    def read_logs(self) -> list[LogEntry]:
        page = self.running_page()
        if page is not None:
            # The sync API delivers browser events only during a call into Playwright;
            # one cheap round trip flushes the console messages already sent. If the
            # page has crashed, app_state() reports it; keep the logs gathered so far.
            with suppress(PlaywrightError):
                page.evaluate("0")
        logs, self._logs = self._logs, []
        return logs

    def _on_console(self, message: ConsoleMessage) -> None:
        level = _CONSOLE_LEVELS.get(message.type, LogLevel.INFO)
        self._logs.append(LogEntry(level, message.text, "console", datetime.now(UTC)))

    def _on_page_error(self, error: PlaywrightError) -> None:
        self._logs.append(LogEntry(LogLevel.ERROR, str(error), "uncaught", datetime.now(UTC)))

    def _on_crash(self, page: Page) -> None:
        self._crashed = True
        self._logs.append(LogEntry(LogLevel.ERROR, "the page crashed", "crash", datetime.now(UTC)))


class WebPageTransport:
    """Carries probe protocol messages to window.nightplay in the device's page."""

    def __init__(self, device: WebDevice) -> None:
        self._device = device

    def __call__(self, method: str, params: Mapping[str, JsonValue]) -> object:
        page = self._device.running_page()
        if page is None:
            raise ProbeUnavailableError(f"{method}: the web game is not running")
        try:
            return page.evaluate(_PROBE_CALL, [method, dict(params)])
        except PlaywrightError as error:
            raise ProbeUnavailableError(f"{method}: {error}") from error
