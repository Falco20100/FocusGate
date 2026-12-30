"""One FocusGate copy per Windows user session (named mutex plus a local socket name)."""

from __future__ import annotations

import ctypes
from ctypes import wintypes

ERROR_ALREADY_EXISTS = 183
INSTANCE_MUTEX = "FocusGate-SingleInstance-Mutex"
INSTANCE_SOCKET_NAME = "FocusGate-SingleInstance-Show"


class SingleInstance:
    """A named Windows mutex. ``acquired`` is True only for the first running copy."""

    def __init__(self, name: str = INSTANCE_MUTEX) -> None:
        self._kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self._kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
        self._kernel32.CreateMutexW.restype = wintypes.HANDLE
        self._kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        self._kernel32.CloseHandle.restype = wintypes.BOOL
        self._handle = None
        self.acquired = False
        handle = self._kernel32.CreateMutexW(None, False, name)
        last_error = ctypes.get_last_error()
        if handle and last_error != ERROR_ALREADY_EXISTS:
            self._handle = handle
            self.acquired = True
        elif handle:
            self._kernel32.CloseHandle(handle)

    def release(self) -> None:
        if self._handle:
            self._kernel32.CloseHandle(self._handle)
            self._handle = None
        self.acquired = False
