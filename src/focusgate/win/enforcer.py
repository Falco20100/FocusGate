"""Close or minimize the distracting window with Win32 APIs."""

from __future__ import annotations

import os
import time

import psutil

from ..core.rules import NEVER_TOUCH


def _protected(exe: str, pid: int) -> bool:
    exe_l = (exe or "").lower()
    return exe_l in NEVER_TOUCH or pid == os.getpid() or pid <= 4


def _window_alive(hwnd: int) -> bool:
    try:
        import win32gui

        return bool(win32gui.IsWindow(hwnd))
    except Exception:
        return False


def _pid_alive(pid: int) -> bool:
    try:
        return psutil.pid_exists(pid) and psutil.Process(pid).is_running()
    except Exception:
        return False


def enforce(hwnd: int, pid: int, exe: str, action: str = "close", strict: bool = False) -> str:
    """Act on the window. Returns: skipped, closed, killed, minimized, failed.

    close   - send WM_CLOSE. With strict=True, terminate the process if the
              window is still open after 1.5 s.
    minimize- SW_MINIMIZE.
    """
    if _protected(exe, pid) or not hwnd:
        return "skipped"
    try:
        import win32con
        import win32gui
    except Exception:
        return "failed"

    try:
        if action == "minimize":
            if not win32gui.IsWindow(hwnd):
                return "skipped"
            win32gui.ShowWindow(hwnd, win32con.SW_MINIMIZE)
            return "minimized"

        if not win32gui.IsWindow(hwnd):
            # The window is gone already. Check the process only in strict mode.
            if strict and _pid_alive(pid):
                _terminate(pid)
                return "killed"
            return "skipped"
        win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
        deadline = time.monotonic() + 1.5
        while time.monotonic() < deadline:
            if not _window_alive(hwnd) or not _pid_alive(pid):
                return "closed"
            time.sleep(0.15)
        if _window_alive(hwnd):
            if strict:
                _terminate(pid)
                return "killed"
            # A second, polite request for apps that ignore the first one.
            win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
            return "closed"
        return "closed"
    except Exception:
        return "failed"


def _terminate(pid: int) -> None:
    try:
        proc = psutil.Process(pid)
        proc.terminate()
        try:
            proc.wait(timeout=2.0)
        except psutil.TimeoutExpired:
            proc.kill()
    except Exception:
        pass
