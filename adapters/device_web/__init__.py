"""The web game in Chromium through Playwright: DevicePort, and ProbePort via window.nightplay."""

from adapters.device_web.device import WebDevice, WebPageTransport, with_parameters
from adapters.device_web.game import WebGame, web_probe

__all__ = ["WebDevice", "WebGame", "WebPageTransport", "web_probe", "with_parameters"]
