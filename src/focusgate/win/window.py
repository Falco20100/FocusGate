"""Active window information and session state via Win32."""

from __future__ import annotations

import ctypes
from dataclasses import dataclass

import psutil

_NEVER = ""


@dataclass
class ActiveWindow:
    hwnd: int = 0
    title: str = ""
    pid: int = 0
    exe: str = ""


def process_exe(pid: int) -> str:
    try:
        return psutil.Process(pid).name()
    except Exception:
        return ""


def get_active_window() -> ActiveWindow:
    """Return the foreground window. On failure returns an empty ActiveWindow."""
    try:
        import win32gui
        import win32process

        hwnd = win32gui.GetForegroundWindow()
        if not hwnd:
            return ActiveWindow()
        title = win32gui.GetWindowText(hwnd) or ""
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        return ActiveWindow(hwnd=int(hwnd), title=title, pid=int(pid or 0), exe=process_exe(int(pid or 0)))
    except Exception:
        return ActiveWindow()


def is_screen_locked() -> bool:
    """True when the workstation is locked or the desktop is not available."""
    try:
        if ctypes.windll.user32.GetForegroundWindow() == 0:
            return True
        info = get_active_window()
        return info.exe.lower() in {"logonui.exe", "lockapp.exe"}
    except Exception:
        return True


def window_rect(hwnd: int) -> tuple[int, int, int, int] | None:
    try:
        import win32gui

        left, top, right, bottom = win32gui.GetWindowRect(hwnd)
        return int(left), int(top), int(right), int(bottom)
    except Exception:
        return None
