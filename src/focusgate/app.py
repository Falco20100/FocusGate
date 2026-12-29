"""Application controller and Qt entry point."""

from __future__ import annotations

import asyncio
import logging
import shutil
import sys
import threading
import time
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from . import APP_NAME, APP_USER_MODEL_ID, __version__, paths
from .core.config import export_config, import_config, load_config, save_config
from .core.db import ContextDB
from .core.history import History
from .core.models import AppConfig, ProviderConfig, RulesConfig, SystemConfig
from .core.monitor import MonitorEngine
from .core.secrets import SecretStore
from .core.state import StudyState
from .ui.dialogs import WelcomeDialog
from .ui.icons import app_icon
from .ui.main_window import MainWindow
from .ui.overlay import NudgeOverlay
from .ui.theme import STATE_COLORS
from .win.capture import capture_screen
from .win.enforcer import enforce
from .win.startup import set_app_user_model_id, set_start_with_windows
from .win.toast import show_toast
from .win.window import get_active_window

log = logging.getLogger(__name__)


class Controller(QObject):
    test_finished = Signal(dict)
    test_failed = Signal(str)
    notification = Signal(str, str, bool)
    navigate_requested = Signal(str)
    settings_imported = Signal()

    def __init__(self) -> None:
        super().__init__()
        from .ai.runtime import write_tinyllm_config

        write_tinyllm_config()
        self.config: AppConfig = load_config()
        self.history = History()
        self.secrets = SecretStore()
        self.db = ContextDB()
        self.state = StudyState(rules=lambda: self.config.rules)
        self._engine = MonitorEngine(
            config_getter=lambda: self.config,
            state=self.state,
            history=self.history,
            secrets=self.secrets,
            capture_fn=lambda win: capture_screen(win),
            window_fn=get_active_window,
            enforce_fn=lambda hwnd, pid, exe, action, strict: enforce(hwnd, pid, exe, action, strict),
            notify_fn=lambda title, body, overlay: self.notification.emit(title, body, overlay),
            knowledge=self.db,
        )

    # ------------------------------------------------------------------ lifecycle
    def start_monitoring(self) -> None:
        self._engine.start()

    def shutdown(self) -> None:
        self._engine.stop()
        try:
            self.db.close()
        except Exception:
            pass

    def data_dir(self) -> Path:
        return paths.app_data_dir()

    # ------------------------------------------------------------------ state
    def snapshot(self) -> dict:
        return self._engine.snapshot()

    def pause(self, minutes: int, reason: str) -> None:
        self._engine.user_pause(minutes, reason)

    def resume(self) -> None:
        self._engine.user_resume()

    def lock_now(self) -> None:
        self._engine.user_lock_now()

    def confirm_finished(self, note: str, proof_path: str | None = None) -> None:
        proof_name: str | None = None
        if proof_path:
            src = Path(proof_path)
            if not src.is_file():
                raise ValueError("The attached file no longer exists.")
            stamp = time.strftime("%Y%m%d-%H%M%S")
            dest = paths.proofs_dir() / f"{stamp}-{src.name}"
            try:
                shutil.copy2(src, dest)
            except OSError as exc:
                raise ValueError(f"Could not attach the file: {exc}") from exc
            proof_name = dest.name
        self._engine.user_confirm_finished(note, proof_name)

    def clear_history(self) -> None:
        self.history.clear()

    # ------------------------------------------------------------------ context and habits
    def save_profile(self, profile: dict[str, str]) -> tuple[bool, str]:
        try:
            self.db.save_profile(profile)
        except Exception as exc:
            return False, f"Could not save your context: {exc}"
        self._engine.request_check_soon()
        return True, "Context saved. FocusGate adds it to the next AI check."

    def add_feedback(self, app: str, verdict: str, note: str = "") -> tuple[bool, str]:
        app = (app or "").strip().lower()
        if not app:
            return False, "Type or choose an app name first, for example steam.exe."
        try:
            self.db.add_correction(time.time(), app, verdict, note)
        except Exception as exc:
            return False, f"Could not save the feedback: {exc}"
        self._engine.request_check_soon()
        if verdict == "on_task":
            return True, f"Learned: {app} is on-task for you. FocusGate now treats it as on-task."
        return True, f"Learned: {app} is a distraction for you. FocusGate now treats it as a distraction."

    def delete_feedback(self, correction_id: int) -> None:
        self.db.delete_correction(correction_id)
        self._engine.request_check_soon()

    def forget_app_history(self, app: str) -> None:
        self.db.delete_app_history(app)

    def forget_learning(self) -> None:
        self.db.clear_learning()

    # ------------------------------------------------------------------ settings
    def save_provider(self, provider: ProviderConfig, key_text: str) -> tuple[bool, str]:
        try:
            self.config = self.config.model_copy(update={"provider": provider})
            save_config(self.config)
        except Exception as exc:
            return False, f"Could not save settings: {exc}"
        key_text = key_text.strip()
        if key_text:
            try:
                self.secrets.set_api_key(key_text)
            except Exception as exc:
                return False, f"Settings saved, but the API key could not be stored: {exc}"
            return True, "Provider settings saved. The API key is stored encrypted for this Windows user."
        return True, "Provider settings saved."

    def clear_api_key(self) -> None:
        self.secrets.clear()

    def save_rules(self, rules: RulesConfig, task_description: str) -> tuple[bool, str]:
        try:
            self.config = self.config.model_copy(
                update={"rules": rules, "task_description": task_description}
            )
            save_config(self.config)
        except Exception as exc:
            return False, f"Could not save rules: {exc}"
        self._engine.request_check_soon()
        return True, "Rules saved and active now."

    def set_start_with_windows(self, enabled: bool) -> None:
        self.config = self.config.model_copy(
            update={"system": SystemConfig(start_with_windows=enabled)}
        )
        save_config(self.config)
        set_start_with_windows(enabled)

    def finish_onboarding(self) -> None:
        self.config = self.config.model_copy(update={"onboarding_done": True})
        save_config(self.config)

    def export_settings(self, path: str) -> None:
        Path(path).write_text(
            __import__("json").dumps(export_config(self.config), indent=2), encoding="utf-8"
        )

    def import_settings(self, path: str) -> None:
        import json

        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError(f"Not a valid settings file: {exc}") from exc
        imported = import_config(data)
        # Keep this PC's startup choice in sync with the imported setting.
        self.config = imported
        save_config(self.config)
        set_start_with_windows(imported.system.start_with_windows)
        self.settings_imported.emit()
        self._engine.request_check_soon()

    # ------------------------------------------------------------------ AI test
    def test_connection_async(self, provider: ProviderConfig, api_key: str) -> None:
        def worker() -> None:
            try:
                result = asyncio.run(self._engine.ai.test_connection(provider, api_key))
                self.test_finished.emit(result)
            except Exception as exc:
                message = str(exc) or type(exc).__name__
                self.test_failed.emit(message[:500])

        threading.Thread(target=worker, name="FocusGateTest", daemon=True).start()


class TrayController(QObject):
    def __init__(self, ctrl: Controller, window: MainWindow, on_quit) -> None:
        super().__init__()
        self.ctrl = ctrl
        self.window = window
        self.on_quit = on_quit
        self.tray = QSystemTrayIcon(app_icon())
        self.menu = QMenu()
        self.open_action = QAction("Open FocusGate", self.menu)
        self.open_action.triggered.connect(window.show_and_raise)
        self.menu.addAction(self.open_action)
        self.status_action = QAction("Status", self.menu)
        self.status_action.setEnabled(False)
        self.menu.addAction(self.status_action)
        self.menu.addSeparator()
        self.pause_actions = []
        for minutes in (15, 30, 60):
            action = QAction(f"Pause for {minutes} minutes...", self.menu)
            action.triggered.connect(lambda _=False, m=minutes: window.pause_minutes(m))
            self.menu.addAction(action)
            self.pause_actions.append(action)
        self.resume_action = QAction("Resume", self.menu)
        self.resume_action.triggered.connect(ctrl.resume)
        self.menu.addAction(self.resume_action)
        self.lock_action = QAction("Lock now (end break)", self.menu)
        self.lock_action.triggered.connect(ctrl.lock_now)
        self.menu.addAction(self.lock_action)
        self.menu.addSeparator()
        self.quit_action = QAction("Quit FocusGate", self.menu)
        self.quit_action.triggered.connect(on_quit)
        self.menu.addAction(self.quit_action)
        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(self._activated)
        self.tray.show()
        self.refresh()

    def _activated(self, reason) -> None:
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self.window.show_and_raise()

    def refresh(self) -> None:
        snap = self.ctrl.snapshot()
        state = snap["state"]
        fg, _ = STATE_COLORS.get(state, STATE_COLORS["monitoring"])
        self.tray.setIcon(app_icon(fg))
        goal_min = int(round(snap["goal_target_seconds"] / 60))
        done_min = int(snap["goal_seconds"] // 60)
        if state == "unlocked":
            left = int(snap["unlock_remaining_s"] // 60)
            tip = f"{APP_NAME} - Break, {left} min left"
        elif state == "paused":
            left = int(snap["pause_remaining_s"] // 60) + 1
            tip = f"{APP_NAME} - Paused, {left} min left"
        else:
            tip = f"{APP_NAME} - {snap['label']} - {done_min}/{goal_min} min"
        self.tray.setToolTip(tip)
        self.status_action.setText(tip.replace(f"{APP_NAME} - ", ""))
        for action in self.pause_actions:
            action.setEnabled(state in ("monitoring", "studying"))
        self.resume_action.setEnabled(state == "paused")
        self.lock_action.setEnabled(state == "unlocked")
        self.open_action.setText("Open FocusGate")

    def notify(self, title: str, body: str) -> None:
        try:
            self.tray.showMessage(title, body, QSystemTrayIcon.Information, 5000)
        except Exception:
            pass


class FocusGateApplication:
    def __init__(self, argv: list[str], start_hidden: bool = False) -> None:
        set_app_user_model_id(APP_USER_MODEL_ID)
        self.qapp = QApplication(argv)
        self.qapp.setApplicationName(APP_NAME)
        self.qapp.setApplicationDisplayName(APP_NAME)
        self.qapp.setApplicationVersion(__version__)
        self.qapp.setWindowIcon(app_icon())
        self.qapp.setQuitOnLastWindowClosed(False)

        self.ctrl = Controller()
        self.window = MainWindow(self.ctrl)
        self.overlay = NudgeOverlay()
        self.tray = TrayController(self.ctrl, self.window, self.quit)
        self._tray_hint_shown = False

        self.ctrl.notification.connect(self._on_notification)
        self.ctrl.navigate_requested.connect(self._navigate)
        self.overlay.clicked.connect(self.window.show_and_raise)
        self.window.hidden_to_tray.connect(self._on_hidden_to_tray)
        self.window.tick.connect(self.tray.refresh)
        self.ctrl.settings_imported.connect(self.window.reload_settings_pages)

        self.ctrl.start_monitoring()
        if start_hidden:
            self.window.hide()
        else:
            self.window.show()
        QTimer.singleShot(400, self._maybe_onboard)

    # ------------------------------------------------------------------ slots
    def _maybe_onboard(self) -> None:
        if self.ctrl.config.onboarding_done:
            return
        dlg = WelcomeDialog(self.window if self.window.isVisible() else None)
        dlg.exec()
        self.ctrl.finish_onboarding()
        if dlg.goto_provider:
            self.window.show_and_raise()
            self._navigate("provider")

    def _navigate(self, key: str) -> None:
        self.window.show_and_raise()
        self.window.navigate(key)

    def _on_notification(self, title: str, body: str, overlay: bool) -> None:
        ok = show_toast(title, body)
        if not ok:
            log.info("Toast unavailable for: %s", title)
        if overlay:
            self.overlay.show_message(title, body)

    def _on_hidden_to_tray(self) -> None:
        if self._tray_hint_shown:
            return
        self._tray_hint_shown = True
        self.tray.notify(
            f"{APP_NAME} is still running",
            "It keeps watching from the tray. Right-click the tray icon to pause or quit.",
        )

    def quit(self) -> None:
        self.ctrl.shutdown()
        self.tray.tray.hide()
        self.overlay.hide()
        self.window.allow_close()
        self.window.close()
        self.qapp.quit()


def run(argv: list[str], start_hidden: bool = False) -> int:
    app = FocusGateApplication(argv, start_hidden=start_hidden)
    return app.qapp.exec()
