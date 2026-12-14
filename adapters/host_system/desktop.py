"""A hidden desktop for a drawn game (ADR-0087): its window is never on the person's screen,
and its mouse capture never reaches the person's cursor.

``HiddenDesktop`` makes a desktop of its own in the session's window station (WinSta0) for
as long as the ``with`` lasts, and closes it after; no Windows setting is changed. The
desktop is not the input desktop, so the person never sees it, and a ClipCursor,
SetCursorPos or SetCapture from a process on it does not reach the person's cursor. Inside
the game nothing differs: a mouse mode it sets stays set (Godot keeps its own state).

``start_on_desktop`` starts a process there: CreateProcessW with ``lpDesktop`` set (Python's
subprocess cannot), its standard output and error in the given files. Its children (the
console build of Godot starts the real one) are on the same desktop.
"""

from __future__ import annotations

import ctypes
import itertools
import msvcrt
import os
import subprocess
from collections.abc import Mapping, Sequence
from ctypes import wintypes
from pathlib import Path
from types import TracebackType
from typing import BinaryIO

WINDOW_STATION = "WinSta0"
_NAMES = itertools.count(1)

_DESKTOP_ALL = 0x01FF  # DESKTOP_READOBJECTS ... DESKTOP_SWITCHDESKTOP
_GENERIC_ALL = 0x10000000
_STARTF_USESTDHANDLES = 0x00000100
_CREATE_UNICODE_ENVIRONMENT = 0x00000400
_CREATE_NEW_PROCESS_GROUP = 0x00000200
_STILL_ACTIVE = 259
_WAIT_OBJECT_0 = 0
_WAIT_TIMEOUT = 0x102
_INFINITE = 0xFFFFFFFF
_UOI_NAME = 2


class DesktopError(OSError):
    """A desktop could not be made, or a process could not be started on it."""


class _StartupInfo(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("lpReserved", wintypes.LPWSTR),
        ("lpDesktop", wintypes.LPWSTR),
        ("lpTitle", wintypes.LPWSTR),
        ("dwX", wintypes.DWORD),
        ("dwY", wintypes.DWORD),
        ("dwXSize", wintypes.DWORD),
        ("dwYSize", wintypes.DWORD),
        ("dwXCountChars", wintypes.DWORD),
        ("dwYCountChars", wintypes.DWORD),
        ("dwFillAttribute", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("wShowWindow", wintypes.WORD),
        ("cbReserved2", wintypes.WORD),
        ("lpReserved2", ctypes.c_void_p),
        ("hStdInput", wintypes.HANDLE),
        ("hStdOutput", wintypes.HANDLE),
        ("hStdError", wintypes.HANDLE),
    ]


class _ProcessInformation(ctypes.Structure):
    _fields_ = [
        ("hProcess", wintypes.HANDLE),
        ("hThread", wintypes.HANDLE),
        ("dwProcessId", wintypes.DWORD),
        ("dwThreadId", wintypes.DWORD),
    ]


def _user32() -> ctypes.WinDLL:
    dll = ctypes.WinDLL("user32", use_last_error=True)
    dll.CreateDesktopW.restype = wintypes.HANDLE
    dll.CreateDesktopW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.c_void_p,
                                   wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p]  # fmt: skip
    dll.CloseDesktop.argtypes = [wintypes.HANDLE]
    dll.OpenInputDesktop.restype = wintypes.HANDLE
    dll.OpenInputDesktop.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    size_p = ctypes.POINTER(wintypes.DWORD)
    dll.GetUserObjectInformationW.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p,
                                              wintypes.DWORD, size_p]  # fmt: skip
    return dll


def _kernel32() -> ctypes.WinDLL:
    dll = ctypes.WinDLL("kernel32", use_last_error=True)
    dll.CreateProcessW.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, ctypes.c_void_p,
                                   ctypes.c_void_p, wintypes.BOOL, wintypes.DWORD,
                                   ctypes.c_void_p, wintypes.LPCWSTR,
                                   ctypes.POINTER(_StartupInfo),
                                   ctypes.POINTER(_ProcessInformation)]  # fmt: skip
    dll.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    dll.WaitForSingleObject.restype = wintypes.DWORD
    dll.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    dll.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    dll.CloseHandle.argtypes = [wintypes.HANDLE]
    return dll


def input_desktop_name() -> str:
    """The name of the desktop the person sees now ("Default")."""
    user32 = _user32()
    handle = user32.OpenInputDesktop(0, False, 0x0001)  # DESKTOP_READOBJECTS
    if not handle:
        raise DesktopError(ctypes.get_last_error(), "OpenInputDesktop failed")
    try:
        return _object_name(user32, handle)
    finally:
        user32.CloseDesktop(handle)


def _object_name(user32: ctypes.WinDLL, handle: int) -> str:
    size = wintypes.DWORD(0)
    user32.GetUserObjectInformationW(handle, _UOI_NAME, None, 0, ctypes.byref(size))
    buffer = ctypes.create_unicode_buffer(max(1, size.value // 2 + 1))
    if not user32.GetUserObjectInformationW(handle, _UOI_NAME, buffer, size, ctypes.byref(size)):
        raise DesktopError(ctypes.get_last_error(), "GetUserObjectInformationW failed")
    return buffer.value


class HiddenDesktop:
    """``with HiddenDesktop() as name``: a new desktop for as long as the block lasts."""

    def __init__(self) -> None:
        self.name = f"NightPlay-{os.getpid()}-{next(_NAMES)}"
        self._handle: int | None = None

    def __enter__(self) -> str:
        user32 = _user32()
        handle = user32.CreateDesktopW(self.name, None, None, 0, _GENERIC_ALL | _DESKTOP_ALL, None)
        if not handle:
            raise DesktopError(ctypes.get_last_error(), f"CreateDesktopW {self.name} failed")
        self._handle = handle
        return self.name

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        if self._handle is not None:
            # The desktop goes away once no process uses it and no handle is left.
            _user32().CloseDesktop(self._handle)
            self._handle = None


class DesktopProcess:
    """What the launcher needs of a started process (as ``subprocess.Popen``)."""

    def __init__(self, info: _ProcessInformation) -> None:
        self.pid = int(info.dwProcessId)
        self._process = info.hProcess
        self.returncode: int | None = None
        _kernel32().CloseHandle(info.hThread)

    def poll(self) -> int | None:
        if self.returncode is None:
            code = wintypes.DWORD()
            if not _kernel32().GetExitCodeProcess(self._process, ctypes.byref(code)):
                raise DesktopError(ctypes.get_last_error(), "GetExitCodeProcess failed")
            if code.value != _STILL_ACTIVE:
                self._done(int(code.value))
        return self.returncode

    def wait(self, timeout: float | None = None) -> int:
        if self.returncode is not None:
            return self.returncode
        limit = _INFINITE if timeout is None else max(0, int(timeout * 1000))
        if _kernel32().WaitForSingleObject(self._process, limit) == _WAIT_TIMEOUT:
            raise subprocess.TimeoutExpired("desktop process", timeout or 0.0)
        code = self.poll()
        assert code is not None
        return code

    def kill(self) -> None:
        if self.returncode is None:
            _kernel32().TerminateProcess(self._process, 1)

    def _done(self, code: int) -> None:
        self.returncode = code
        _kernel32().CloseHandle(self._process)


def start_on_desktop(
    command: Sequence[str],
    *,
    desktop: str,
    env: Mapping[str, str],
    stdout: BinaryIO,
    stderr: BinaryIO,
) -> DesktopProcess:
    """Start ``command`` on ``desktop`` (a HiddenDesktop's name), its output in the files."""
    handles = [msvcrt.get_osfhandle(f.fileno()) for f in (stdout, stderr)]
    for handle in handles:
        os.set_handle_inheritable(handle, True)
    null = Path(os.devnull).open("rb")  # noqa: SIM115 (closed below, after the start)
    null_handle = msvcrt.get_osfhandle(null.fileno())
    os.set_handle_inheritable(null_handle, True)
    try:
        info = _StartupInfo()
        info.cb = ctypes.sizeof(_StartupInfo)
        info.lpDesktop = f"{WINDOW_STATION}\\{desktop}"
        info.dwFlags = _STARTF_USESTDHANDLES
        info.hStdInput, info.hStdOutput, info.hStdError = null_handle, handles[0], handles[1]
        block = "".join(f"{k}={v}\0" for k, v in env.items()) + "\0"
        # The block holds NULs, so it is copied as bytes (a buffer's value would stop at one).
        environment = (ctypes.c_wchar * len(block)).from_buffer_copy(block.encode("utf-16-le"))
        line = ctypes.create_unicode_buffer(subprocess.list2cmdline(list(command)))
        process = _ProcessInformation()
        flags = _CREATE_UNICODE_ENVIRONMENT | _CREATE_NEW_PROCESS_GROUP
        if not _kernel32().CreateProcessW(None, line, None, None, True, flags,
                                          ctypes.cast(environment, ctypes.c_void_p), None,
                                          ctypes.byref(info), ctypes.byref(process)):  # fmt: skip
            raise DesktopError(ctypes.get_last_error(), f"cannot start {command[0]} on {desktop}")
    finally:
        for handle in handles:
            os.set_handle_inheritable(handle, False)
        null.close()
    return DesktopProcess(process)
