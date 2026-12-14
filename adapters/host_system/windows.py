"""The Windows calls behind SystemHost: the process table and the power-throttling state.

Microsoft Learn, "Quality of Service" and SetProcessInformation: with ControlMask =
PROCESS_POWER_THROTTLING_EXECUTION_SPEED and StateMask = 0 the system no longer decides
by itself, and the process is HighQoS.
"""

from __future__ import annotations

import sys

assert sys.platform == "win32"

import ctypes  # noqa: E402
from ctypes import wintypes  # noqa: E402

_SNAPSHOT_PROCESSES = 0x2
_SET_INFORMATION = 0x0200
_QUERY_LIMITED_INFORMATION = 0x1000
_POWER_THROTTLING = 4  # PROCESS_INFORMATION_CLASS.ProcessPowerThrottling
_VERSION = 1
_EXECUTION_SPEED = 0x1
_INVALID_HANDLE = wintypes.HANDLE(-1).value

# (ControlMask, StateMask)
UNSET = (0, 0)  # the system decides
HIGH_QOS = (_EXECUTION_SPEED, 0)  # execution speed: ours to say, and not throttled


class _Entry(ctypes.Structure):
    _fields_ = (
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.c_void_p),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", wintypes.LONG),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", wintypes.WCHAR * 260),
    )


class _State(ctypes.Structure):
    _fields_ = (
        ("Version", wintypes.ULONG),
        ("ControlMask", wintypes.ULONG),
        ("StateMask", wintypes.ULONG),
    )


_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
_k32.CreateToolhelp32Snapshot.argtypes = (wintypes.DWORD, wintypes.DWORD)
_k32.Process32FirstW.argtypes = (wintypes.HANDLE, ctypes.POINTER(_Entry))
_k32.Process32NextW.argtypes = (wintypes.HANDLE, ctypes.POINTER(_Entry))
_k32.OpenProcess.restype = wintypes.HANDLE
_k32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
_k32.GetCurrentProcess.restype = wintypes.HANDLE
_k32.GetCurrentProcessId.restype = wintypes.DWORD
_k32.CloseHandle.argtypes = (wintypes.HANDLE,)
_INFORMATION = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)
_k32.SetProcessInformation.argtypes = _INFORMATION
_k32.SetProcessInformation.restype = wintypes.BOOL
_k32.GetProcessInformation.argtypes = _INFORMATION
_k32.GetProcessInformation.restype = wintypes.BOOL


def own_pid() -> int:
    return int(_k32.GetCurrentProcessId())


def parents() -> dict[int, int]:
    """Every process of the system: pid -> the pid of the process that started it."""
    snapshot = _k32.CreateToolhelp32Snapshot(_SNAPSHOT_PROCESSES, 0)
    if snapshot in (None, _INVALID_HANDLE):
        return {}
    table: dict[int, int] = {}
    entry = _Entry()
    entry.dwSize = ctypes.sizeof(_Entry)
    try:
        more = _k32.Process32FirstW(snapshot, ctypes.byref(entry))
        while more:
            table[int(entry.th32ProcessID)] = int(entry.th32ParentProcessID)
            more = _k32.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        _k32.CloseHandle(snapshot)
    return table


def tag_high_qos(pid: int) -> bool:
    """Take the process out of the system's throttling. False when it could not be done
    (the process has ended, or is not ours to change)."""
    handle = _k32.OpenProcess(_SET_INFORMATION, False, pid)
    if not handle:
        return False
    try:
        state = _State(_VERSION, *HIGH_QOS)
        size = ctypes.sizeof(state)
        done = _k32.SetProcessInformation(handle, _POWER_THROTTLING, ctypes.byref(state), size)
        return bool(done)
    finally:
        _k32.CloseHandle(handle)


def power_throttling(pid: int | None) -> tuple[int, int] | None:
    """(ControlMask, StateMask) of a process (None: this one); None when it cannot be read."""
    if pid is None:
        handle = _k32.GetCurrentProcess()
    else:
        handle = _k32.OpenProcess(_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return None
    try:
        state = _State(_VERSION, 0, 0)
        size = ctypes.sizeof(state)
        if not _k32.GetProcessInformation(handle, _POWER_THROTTLING, ctypes.byref(state), size):
            return None
        return int(state.ControlMask), int(state.StateMask)
    finally:
        if pid is not None:
            _k32.CloseHandle(handle)


_STILL_ACTIVE = 259
_k32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
_k32.GetExitCodeProcess.restype = wintypes.BOOL


def running(pid: int) -> bool:
    """Is pid a process that has not ended? (A pid can be given to a new process later.)"""
    handle = _k32.OpenProcess(_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return False
    try:
        code = wintypes.DWORD()
        if not _k32.GetExitCodeProcess(handle, ctypes.byref(code)):
            return False
        return code.value == _STILL_ACTIVE
    finally:
        _k32.CloseHandle(handle)
