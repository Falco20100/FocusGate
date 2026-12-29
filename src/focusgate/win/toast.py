"""Native Windows toast notifications, with a safe failure return."""

from __future__ import annotations

import logging

from .. import APP_NAME

log = logging.getLogger(__name__)


def show_toast(title: str, body: str) -> bool:
    """Show a Windows toast. Returns False when toasts are not available."""
    try:
        from windows_toasts import Toast, WindowsToaster

        toaster = WindowsToaster(APP_NAME)
        toast = Toast()
        toast.text_fields = [title, body]
        toaster.show_toast(toast)
        return True
    except Exception as exc:  # pragma: no cover - depends on Windows runtime
        log.warning("Toast failed: %s", exc)
        return False
