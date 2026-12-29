"""Close or minimize the distracting window with Win32 APIs."""

from __future__ import annotations

import os
import time

import psutil

from ..core.rules import BROWSER_EXES, NEVER_TOUCH


def target_action(exe: str, action: str) -> str:
    """Browsers lose the active tab only, never the whole window."""
    if action == "close" and (exe or "").strip().lower() in BROWSER_EXES:
        return "close_tab"
    return action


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
    """Act on the window. Returns: skipped, closed, killed, minimized, tab_closed, failed.

    close   - send WM_CLOSE. With strict=True, terminate the process if the
              window is still open after 1.5 s.
    close_tab - browsers only: focus the window and send Ctrl+W to close the
              active tab. The browser window and the other tabs stay open.
    minimize- SW_MINIMIZE.
    """
    action = target_action(exe, action)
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

        if action == "close_tab":
            if not win32gui.IsWindow(hwnd):
                return "skipped"
            if not _focus_window(hwnd):
                return "failed"
            _send_ctrl_w()
            return "tab_closed"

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


def _focus_window(hwnd: int) -> bool:
    """Bring the browser window to the foreground so Ctrl+W goes to it."""
    try:
        import win32api
        import win32con
        import win32gui
        import win32process
    except Exception:
        return False
    try:
        if not win32gui.IsWindow(hwnd):
            return False
        if win32gui.GetForegroundWindow() == hwnd:
            return True
        if win32gui.IsIconic(hwnd):
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        current = win32api.GetCurrentThreadId()
        target_thread = win32process.GetWindowThreadProcessId(hwnd)[0]
        fg = win32gui.GetForegroundWindow()
        fg_thread = win32process.GetWindowThreadProcessId(fg)[0] if fg else 0
        attached: list[int] = []
        for thread in (fg_thread, target_thread):
            if thread and thread != current and thread not in attached:
                try:
                    win32process.AttachThreadInput(current, thread, True)
                    attached.append(thread)
                except Exception:
                    pass
        try:
            win32gui.BringWindowToTop(hwnd)
            win32gui.SetForegroundWindow(hwnd)
        finally:
            for thread in attached:
                try:
                    win32process.AttachThreadInput(current, thread, False)
                except Exception:
                    pass
        deadline = time.monotonic() + 0.6
        while time.monotonic() < deadline:
            if win32gui.GetForegroundWindow() == hwnd:
                return True
            time.sleep(0.05)
        return win32gui.GetForegroundWindow() == hwnd
    except Exception:
        return False


def _send_ctrl_w() -> None:
    """Send Ctrl+W to the foreground window (close the active tab)."""
    try:
        import win32api
        import win32con
    except Exception:
        return
    win32api.keybd_event(win32con.VK_CONTROL, 0, 0, 0)
    time.sleep(0.02)
    win32api.keybd_event(ord("W"), 0, 0, 0)
    time.sleep(0.02)
    win32api.keybd_event(ord("W"), 0, win32con.KEYEVENTF_KEYUP, 0)
    time.sleep(0.02)
    win32api.keybd_event(win32con.VK_CONTROL, 0, win32con.KEYEVENTF_KEYUP, 0)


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
