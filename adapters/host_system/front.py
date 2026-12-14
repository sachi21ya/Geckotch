"""ScreenWatchPort on Windows (ADR-0087): the program whose window is in front, and the cursor.

Only the program's file name is read, never a window's title (it may hold what the person is
working on).
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from pathlib import PureWindowsPath

_QUERY_LIMITED = 0x1000  # PROCESS_QUERY_LIMITED_INFORMATION


class SystemFront:
    def __init__(self) -> None:
        self._user32 = ctypes.WinDLL("user32", use_last_error=True)
        self._kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self._user32.GetForegroundWindow.restype = wintypes.HWND
        dword_p = ctypes.POINTER(wintypes.DWORD)
        self._user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, dword_p]
        self._kernel32.OpenProcess.restype = wintypes.HANDLE
        self._kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        self._kernel32.QueryFullProcessImageNameW.argtypes = [
            wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, dword_p]  # fmt: skip
        self._kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

    def front(self) -> str:
        window = self._user32.GetForegroundWindow()
        if not window:
            return ""
        pid = wintypes.DWORD()
        self._user32.GetWindowThreadProcessId(window, ctypes.byref(pid))
        process = self._kernel32.OpenProcess(_QUERY_LIMITED, False, pid.value)
        if not process:
            return f"pid {pid.value}"
        try:
            size = wintypes.DWORD(1024)
            buffer = ctypes.create_unicode_buffer(size.value)
            if not self._kernel32.QueryFullProcessImageNameW(
                process, 0, buffer, ctypes.byref(size)
            ):
                return f"pid {pid.value}"
            return PureWindowsPath(buffer.value).name
        finally:
            self._kernel32.CloseHandle(process)

    def cursor(self) -> tuple[int, int]:
        point = wintypes.POINT()
        if not self._user32.GetCursorPos(ctypes.byref(point)):
            return (-1, -1)
        return (int(point.x), int(point.y))
