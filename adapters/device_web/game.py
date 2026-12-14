"""Start and stop the browser that hosts the web game (outside the ports, ADR-0008)."""

from __future__ import annotations

from types import TracebackType
from typing import Self

from playwright.sync_api import Browser, Playwright, sync_playwright
from playwright.sync_api import Error as PlaywrightError

from adapters.device_web.device import DEFAULT_VIEWPORT, WebDevice, WebPageTransport
from adapters.probe_protocol import ProtocolProbe
from core.model import Size
from core.ports import DeviceUnavailableError


def web_probe(device: WebDevice) -> ProtocolProbe:
    """The probe of the game running in ``device``."""
    return ProtocolProbe(WebPageTransport(device))


class WebGame:
    """Chromium hosting the web game, with its device and probe.

    Use it as a context manager: it starts Playwright and the browser on entry and
    closes both on exit.
    """

    def __init__(
        self, url: str, *, viewport: Size = DEFAULT_VIEWPORT, headless: bool = True
    ) -> None:
        self._url = url
        self._viewport = viewport
        self._headless = headless
        self._playwright: Playwright | None = None
        self._browser: Browser | None = None
        self._device: WebDevice | None = None
        self._probe: ProtocolProbe | None = None

    @property
    def device(self) -> WebDevice:
        if self._device is None:
            raise RuntimeError("WebGame is used outside its with-block")
        return self._device

    @property
    def probe(self) -> ProtocolProbe:
        if self._probe is None:
            raise RuntimeError("WebGame is used outside its with-block")
        return self._probe

    def __enter__(self) -> Self:
        playwright = sync_playwright().start()
        try:
            self._browser = playwright.chromium.launch(headless=self._headless)
        except PlaywrightError as error:
            playwright.stop()
            raise DeviceUnavailableError(f"cannot start Chromium: {error}") from error
        self._playwright = playwright
        self._device = WebDevice(self._browser, self._url, self._viewport)
        self._probe = web_probe(self._device)
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        if self._device is not None:
            self._device.close_app()
        if self._browser is not None:
            self._browser.close()
        if self._playwright is not None:
            self._playwright.stop()
        self._browser = self._playwright = None
