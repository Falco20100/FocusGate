"""Native Windows toast notifications, with a safe failure return.

A toast can carry up to two buttons. Each button has a label and an action key;
the key is passed to ``on_action`` when the user clicks it. Actionable toasts need
a registered toast activator on some systems; when that is missing, a plain toast
without buttons is shown instead (the on-screen banner still has the buttons).
"""

from __future__ import annotations

import logging
from typing import Callable

from .. import APP_NAME

log = logging.getLogger(__name__)

# Keep toasters alive while the user may still click a button.
_LIVE_TOASTERS: list = []


def show_toast(
    title: str,
    body: str,
    actions: list[tuple[str, str]] | None = None,
    on_action: Callable[[str], None] | None = None,
) -> bool:
    """Show a Windows toast. Returns False when toasts are not available."""
    try:
        from windows_toasts import Toast, WindowsToaster

        toast = Toast()
        toast.text_fields = [title, body]

        if actions:
            try:
                from windows_toasts import InteractableWindowsToaster, ToastButton

                toaster = InteractableWindowsToaster(APP_NAME)
                if on_action is not None:
                    def _activated(args) -> None:
                        try:
                            key = str(getattr(args, "arguments", "") or "")
                        except Exception:
                            key = ""
                        if key:
                            try:
                                on_action(key)
                            except Exception:
                                log.exception("Toast action failed")

                    toaster.on_activated = _activated
                toast.actions = [ToastButton(content=label, arguments=key) for label, key in actions[:2]]
                toaster.show_toast(toast)
                _LIVE_TOASTERS.append(toaster)
                del _LIVE_TOASTERS[:-5]
                return True
            except Exception as exc:
                log.info("Actionable toast unavailable, showing a plain toast: %s", exc)

        plain = Toast()
        plain.text_fields = [title, body]
        WindowsToaster(APP_NAME).show_toast(plain)
        return True
    except Exception as exc:  # pragma: no cover - depends on Windows runtime
        log.warning("Toast failed: %s", exc)
        return False
