"""BrowserPort on the standard library: the person's default browser (ADR-0090)."""

from __future__ import annotations

import webbrowser


class SystemBrowser:
    def open(self, url: str) -> bool:
        try:
            return webbrowser.open(url, new=2)
        except webbrowser.Error:
            return False
