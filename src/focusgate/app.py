"""Application controller and Qt entry point."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import sys
import threading
import time
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QAction
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox, QSystemTrayIcon

from . import APP_NAME, APP_USER_MODEL_ID, __version__, paths
from .core import watchdog as watchdog_mod
from .core.browser_bridge import BrowserBridge
from .core.config import export_config, import_config, load_config, save_config
from .core.db import ContextDB
from .core.history import History
from .core.lock import hash_passphrase, verify_passphrase
from .core.models import AppConfig, ProviderConfig, RulesConfig, SystemConfig
from .core.monitor import MonitorEngine
from .core.rules import NEVER_TOUCH, match_site
from .core.secrets import SecretStore
from .core.state import StudyState
from .core.updates import download_installer, fetch_latest_release
from .ui.dialogs import SetupWizard, ask_passphrase
from .ui.icons import app_icon
from .ui.main_window import MainWindow
from .ui.overlay import NudgeOverlay
from .ui.theme import STATE_COLORS
from .ui.widgets import WheelGuard
from .win.capture import capture_screen
from .win.enforcer import enforce
from .win.single_instance import INSTANCE_MUTEX, INSTANCE_SOCKET_NAME, SingleInstance
from .win.startup import set_app_user_model_id, set_start_with_windows
from .win.toast import show_toast
from .win.updater import launch_installer_and_restart
from .win.window import get_active_window

log = logging.getLogger(__name__)


class Controller(QObject):
    test_finished = Signal(dict)
    test_failed = Signal(str)
    notification = Signal(str, str, bool)
    navigate_requested = Signal(str)
    settings_imported = Signal()
    action_prompt = Signal(dict)
    presets_changed = Signal()
    update_result = Signal(str)
    update_available = Signal(str, str, str)
    update_progress = Signal(str)
    update_failed = Signal(str)
    update_downloaded = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        from .ai.runtime import write_tinyllm_config

        write_tinyllm_config()
        self.config: AppConfig = load_config()
        self.history = History()
        self.secrets = SecretStore()
        self.db = ContextDB()
        self._pending_update: dict | None = None
        self.bridge = BrowserBridge(port=self.config.system.browser_bridge_port)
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
            prompt_fn=lambda payload: self.action_prompt.emit(payload),
            tab_report_fn=self._tab_report,
        )
        if self.lock_enabled() and not self.state.data.clean_shutdown:
            self.history.add("bypass", action="unclean_exit", reason="FocusGate was closed while monitoring")
        self.state.mark_running()
        self.bridge.tab_verdict_fn = self._tab_verdict
        if self.config.system.browser_bridge_enabled:
            self.bridge.start()
        if self.lock_enabled() and self.config.system.watchdog_enabled:
            watchdog_mod.spawn()

    # ------------------------------------------------------------------ lifecycle
    def start_monitoring(self) -> None:
        if self.config.system.browser_bridge_enabled:
            self.bridge.start()
        self._engine.start()

    def shutdown(self) -> None:
        self._engine.stop()
        self.bridge.stop()
        try:
            self.state.mark_clean()
        except Exception:
            pass
        try:
            self.db.close()
        except Exception:
            pass

    # ------------------------------------------------------------------ browser bridge
    def _tab_report(self) -> dict | None:
        if not self.config.system.browser_bridge_enabled:
            return None
        return self.bridge.latest(max_age_s=20.0)

    def bridge_status(self) -> dict:
        return {
            "running": self.bridge.running,
            "port": self.bridge.port,
            "report": self.bridge.latest(max_age_s=60.0),
        }

    def _tab_verdict(self, url: str, title: str = "") -> dict:
        """Answer the extension: should this tab be blocked, and why?"""
        rules = self.config.rules
        if match_site(rules.private_sites, url) or match_site(rules.allowed_sites, url):
            return {"action": "allow"}
        hit = match_site(rules.blocked_sites, url)
        if hit:
            return {"action": "block", "reason": f"{hit} is on your blocked sites", "site": hit}
        block = self._engine.site_block(url)
        if block:
            return {
                "action": "block", "reason": "Cooling-off block is active. Come back to your task.",
                "site": block.get("site", ""), "until_s": block.get("until_s"),
            }
        return {"action": "allow"}

    def set_browser_bridge(self, enabled: bool) -> None:
        system = self.config.system.model_copy(update={"browser_bridge_enabled": bool(enabled)})
        self.config = self.config.model_copy(update={"system": system})
        save_config(self.config)
        if enabled:
            self.bridge.start()
        else:
            self.bridge.stop()
        self._engine.request_check_soon()

    # ------------------------------------------------------------------ commitment lock
    def lock_enabled(self) -> bool:
        return bool(self.config.system.lock_enabled and self.config.system.lock_hash)

    def verify_lock(self, passphrase: str) -> bool:
        return verify_passphrase(passphrase, self.config.system.lock_hash)

    def set_lock(self, passphrase: str) -> tuple[bool, str]:
        try:
            digest = hash_passphrase(passphrase)
        except ValueError as exc:
            return False, str(exc)
        system = self.config.system.model_copy(update={"lock_enabled": True, "lock_hash": digest})
        self.config = self.config.model_copy(update={"system": system})
        save_config(self.config)
        if self.config.system.watchdog_enabled:
            watchdog_mod.spawn()
        return True, "Commitment lock is on. Pause, break unlock and quit now ask for your passphrase."

    def disable_lock(self, passphrase: str) -> tuple[bool, str]:
        if not self.lock_enabled():
            return True, "The lock is already off."
        if not self.verify_lock(passphrase):
            return False, "The passphrase is wrong."
        system = self.config.system.model_copy(update={"lock_enabled": False, "lock_hash": ""})
        self.config = self.config.model_copy(update={"system": system})
        save_config(self.config)
        self.history.add("bypass", action="lock_off", reason="Commitment lock turned off")
        return True, "Commitment lock is off."

    def check_lock(self, passphrase: str, action: str) -> None:
        if not self.lock_enabled():
            return
        if not self.verify_lock(passphrase):
            raise ValueError("The passphrase is wrong.")
        self.history.add("bypass", action=action, reason="Passphrase used")

    def quit_needs_passphrase(self) -> bool:
        """True when a locked session is running and quit protection is on."""
        if not self.lock_enabled() or not self.config.system.quit_protection:
            return False
        try:
            return self.snapshot().get("state") in ("monitoring", "studying")
        except Exception:
            return False

    def approve_quit(self, passphrase: str = "") -> tuple[bool, str]:
        """Check the passphrase before a quit during a locked session."""
        if not self.quit_needs_passphrase():
            return True, ""
        if not self.verify_lock(passphrase):
            self.history.add("bypass", action="quit_attempt", reason="Wrong or empty passphrase")
            return False, "The passphrase is wrong. FocusGate stays on."
        self.history.add("bypass", action="quit", reason="Passphrase used to quit while locked")
        return True, "Quit approved."

    def set_system_flag(self, field: str, enabled: bool) -> tuple[bool, str]:
        if field not in ("quit_protection", "watchdog_enabled"):
            return False, "Unknown system setting."
        system = SystemConfig(**{**self.config.system.model_dump(), field: bool(enabled)})
        self.config = self.config.model_copy(update={"system": system})
        save_config(self.config)
        if field == "watchdog_enabled" and enabled and self.lock_enabled():
            watchdog_mod.spawn()
        return True, "Saved."

    def data_dir(self) -> Path:
        return paths.app_data_dir()

    # ------------------------------------------------------------------ state
    def snapshot(self) -> dict:
        return self._engine.snapshot()

    def pause(self, minutes: int, reason: str, passphrase: str = "") -> None:
        self.check_lock(passphrase, "pause")
        self._engine.user_pause(minutes, reason)

    def resume(self) -> None:
        self._engine.user_resume()

    def lock_now(self) -> None:
        self._engine.user_lock_now()

    def confirm_finished(self, note: str, proof_path: str | None = None, passphrase: str = "") -> None:
        self.check_lock(passphrase, "unlock")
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

    def confirm_close_now(self) -> bool:
        return self._engine.confirm_close_now()

    def cancel_warning_on_task(self) -> bool:
        return self._engine.cancel_pending_on_task()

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
    def save_provider(self, provider: ProviderConfig, key_text: str, fallback_key_text: str = "") -> tuple[bool, str]:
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
        fb_text = (fallback_key_text or "").strip()
        if fb_text:
            try:
                self.secrets.set_fallback_key(fb_text)
            except Exception as exc:
                return False, f"Settings saved, but the second-opinion API key could not be stored: {exc}"
            return True, "Provider settings saved. Both API keys are stored encrypted for this Windows user."
        return True, "Provider settings saved."

    def clear_api_key(self) -> None:
        self.secrets.clear()

    def clear_fallback_key(self) -> None:
        self.secrets.set_fallback_key("")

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
        system = SystemConfig(**{**self.config.system.model_dump(), "start_with_windows": bool(enabled)})
        self.config = self.config.model_copy(update={"system": system})
        save_config(self.config)
        set_start_with_windows(enabled)

    def update_rule_fields(self, **fields) -> tuple[bool, str]:
        """Change some rule fields (e.g. private lists) with full validation."""
        try:
            rules = RulesConfig(**{**self.config.rules.model_dump(), **fields})
            self.config = self.config.model_copy(update={"rules": rules})
            save_config(self.config)
        except Exception as exc:
            text = str(exc)
            lines = [ln.strip() for ln in text.splitlines() if "Value error" in ln or "validation error" in ln.lower()]
            return False, (" ".join(lines).replace("Value error, ", "")[:400] if lines else text[:400])
        self._engine.request_check_soon()
        return True, "Saved."

    def start_study_session(self, preset_id: int | None = None) -> tuple[bool, str]:
        """One click: apply the preset, close known distractions, start checking."""
        if preset_id is not None:
            self.apply_preset(int(preset_id))
        closed = 0
        try:
            import psutil

            rules = self.config.rules
            wanted = {
                e.strip().lower() for e in rules.blocked
                if e.strip().lower().endswith(".exe") and e.strip().lower() not in NEVER_TOUCH
            }
            if wanted:
                for proc in psutil.process_iter(["name"]):
                    try:
                        if (proc.info.get("name") or "").lower() in wanted:
                            proc.terminate()
                            closed += 1
                    except Exception:
                        continue
        except Exception:
            log.exception("Could not close blocked apps for the study session")
        self.start_monitoring()
        self._engine.request_check_soon()
        if closed:
            return True, f"Study session started. Closed {closed} blocked app(s)."
        return True, "Study session started. Stay on task."

    def check_updates_async(self, startup: bool = False) -> None:
        """Check GitHub in the background.

        startup=True is the silent check at app start: it reports only a newer
        version, and network errors stay silent. A manual check always reports
        the result, including errors.
        """
        threading.Thread(
            target=self._run_update_check, args=(startup,), name="FocusGateUpdate", daemon=True
        ).start()

    def _run_update_check(self, startup: bool = False) -> None:
        try:
            info = fetch_latest_release(__version__)
        except Exception as exc:
            if startup:
                log.info("Startup update check failed: %s", exc)
                return
            self.update_result.emit(
                f"Could not check for updates ({type(exc).__name__}). "
                "The GitHub repository may be private, or you are offline."
            )
            return
        if not info.newer:
            self._pending_update = None
            if not startup:
                self.update_result.emit(info.message)
            return
        notice = info.message
        message = notice
        if info.page_url:
            message += f" Download: {info.page_url}"
        self.update_result.emit(message)
        self._pending_update = {
            "message": notice,
            "page_url": info.page_url,
            "installer_url": info.installer_url,
            "installer_name": info.installer_name,
            "installer_sha256": info.installer_sha256,
        }
        self.update_available.emit(notice, info.page_url, info.installer_url)

    # ------------------------------------------------------------------ in-app update
    def update_needs_passphrase(self) -> bool:
        """True when an update would quit a locked session."""
        return self.quit_needs_passphrase()

    def approve_update(self, passphrase: str = "") -> tuple[bool, str]:
        """Check the passphrase before an update during a locked session."""
        if not self.update_needs_passphrase():
            return True, ""
        if not self.verify_lock(passphrase):
            self.history.add("bypass", action="update_attempt", reason="Wrong or empty passphrase")
            return False, "The passphrase is wrong. FocusGate stays on."
        self.history.add("bypass", action="update", reason="Passphrase used to update while locked")
        return True, "Update approved."

    def start_update(self, passphrase: str = "") -> tuple[bool, str]:
        """Start the in-app update: download the installer, then install and restart."""
        info = self._pending_update
        if not info:
            return False, "No update is ready. Press Check for updates first."
        if not info.get("installer_url"):
            return False, "This release has no installer file. Use Open release page instead."
        if not getattr(sys, "frozen", False):
            return False, "In-app update works only in the installed app."
        ok, message = self.approve_update(passphrase)
        if not ok:
            return False, message
        threading.Thread(
            target=self._download_update, args=(dict(info),), name="FocusGateDownload", daemon=True
        ).start()
        return True, "Downloading update..."

    def _download_update(self, info: dict) -> None:
        import tempfile

        self.update_progress.emit("Downloading update...")
        last = {"pct": -1}

        def on_progress(pct: int | None) -> None:
            if pct is not None and pct != last["pct"]:
                last["pct"] = pct
                self.update_progress.emit(f"Downloading update... {pct}%")

        try:
            dest_dir = Path(tempfile.mkdtemp(prefix="FocusGateUpdate-"))
            path = download_installer(
                info["installer_url"],
                dest_dir,
                info.get("installer_name", ""),
                info.get("installer_sha256", ""),
                on_progress,
            )
        except Exception as exc:
            log.info("Update download failed: %s", exc)
            self.update_failed.emit(str(exc) or type(exc).__name__)
            return
        self.update_progress.emit("Installing update. FocusGate will close and restart.")
        self.update_downloaded.emit(str(path))

    def finish_onboarding(self) -> None:
        self.config = self.config.model_copy(update={"onboarding_done": True})
        save_config(self.config)

    def export_settings(self, path: str) -> None:
        data = {
            "focusgate_backup": 2,
            "app": export_config(self.config),
            "context": self.db.export_context(),
        }
        Path(path).write_text(json.dumps(data, indent=2), encoding="utf-8")

    def import_settings(self, path: str) -> None:
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError(f"Not a valid settings file: {exc}") from exc
        if not isinstance(data, dict):
            raise ValueError("Not a valid settings file.")
        if isinstance(data.get("app"), dict):
            imported = import_config(data["app"])
            context = data.get("context")
        else:
            imported = import_config(data)  # v1.1 backup: settings only
            context = None
        # Keep this PC's startup choice in sync with the imported setting.
        self.config = imported
        save_config(self.config)
        set_start_with_windows(imported.system.start_with_windows)
        if isinstance(context, dict):
            self.db.import_context(context)
        self.presets_changed.emit()
        self.settings_imported.emit()
        self._engine.request_check_soon()

    def reset_to_defaults(self, passphrase: str = "") -> tuple[bool, str]:
        """Reset the whole app: settings, API keys, context, presets, learning, progress and history.

        If the commitment lock is on, the passphrase is needed, so the reset button
        cannot be used as a quick way around a locked session.
        """
        if self.lock_enabled():
            if not self.verify_lock(passphrase):
                self.history.add("bypass", action="reset_attempt", reason="Wrong or empty passphrase")
                return False, "The passphrase is wrong. Nothing was reset."
        was_startup = bool(self.config.system.start_with_windows)
        try:
            if was_startup:
                set_start_with_windows(False)
            self.secrets.clear()
            self.secrets.set_fallback_key("")
            self.db.reset_all()
            self.history.clear()
            self.state.reset()
            self.config = AppConfig(onboarding_done=True)
            save_config(self.config)
            self._engine.reset_runtime()
        except Exception as exc:
            log.exception("Reset to defaults failed")
            return False, f"Could not reset FocusGate: {exc}"
        if self.config.system.browser_bridge_enabled:
            self.bridge.start()
        else:
            self.bridge.stop()
        self.presets_changed.emit()
        self.settings_imported.emit()
        return True, (
            "FocusGate was reset to defaults. Settings, API keys, context, feedback, "
            "study presets, learning data, progress and history were deleted."
        )

    # ------------------------------------------------------------------ task and presets
    def set_task(self, text: str) -> tuple[bool, str]:
        cleaned = " ".join((text or "").split())[:300]
        if not cleaned:
            return False, "Write what you are working on first."
        self.config = self.config.model_copy(update={"task_description": cleaned})
        save_config(self.config)
        self._engine.request_check_soon()
        return True, f"Now studying: {cleaned}"

    def list_presets(self) -> list[dict]:
        try:
            return self.db.list_presets()
        except Exception:
            log.exception("Could not read study presets")
            return []

    def save_preset(self, name: str, task: str, allowed_apps: list[str], goal_minutes: int) -> tuple[bool, str]:
        cleaned = " ".join((name or "").split()).strip()
        if not cleaned:
            return False, "Give the preset a name first."
        try:
            self.db.save_preset(cleaned, task, allowed_apps, int(goal_minutes))
        except Exception as exc:
            return False, f"Could not save the preset: {exc}"
        self.presets_changed.emit()
        return True, f"Preset '{cleaned}' saved."

    def delete_preset(self, preset_id: int) -> None:
        self.db.delete_preset(int(preset_id))
        self.presets_changed.emit()

    def apply_preset(self, preset_id: int) -> tuple[bool, str]:
        preset = next((p for p in self.list_presets() if p["id"] == int(preset_id)), None)
        if preset is None:
            return False, "That preset no longer exists."
        rules = self.config.rules.model_copy(update={
            "allowed_apps": list(preset["allowed_apps"]),
            "goal_minutes": int(preset["goal_minutes"]),
        })
        task = preset["task"] or self.config.task_description
        self.config = self.config.model_copy(update={"rules": rules, "task_description": task})
        save_config(self.config)
        self.settings_imported.emit()
        self._engine.request_check_soon()
        return True, f"Preset applied: {preset['name']}"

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
        self.presets_menu = QMenu("Study preset", self.menu)
        self.menu.addMenu(self.presets_menu)
        self._preset_sig: tuple | None = None
        ctrl.presets_changed.connect(self.rebuild_presets)
        self.rebuild_presets()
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
        try:
            locked_quit = self.ctrl.quit_needs_passphrase()
        except Exception:
            locked_quit = False
        self.quit_action.setText("Quit FocusGate (locked, passphrase)" if locked_quit else "Quit FocusGate")

    def notify(self, title: str, body: str) -> None:
        try:
            self.tray.showMessage(title, body, QSystemTrayIcon.Information, 5000)
        except Exception:
            pass

    def rebuild_presets(self) -> None:
        presets = self.ctrl.list_presets()
        sig = tuple((p["id"], p["name"]) for p in presets)
        if sig == self._preset_sig:
            return
        self._preset_sig = sig
        self.presets_menu.clear()
        if not presets:
            empty = self.presets_menu.addAction("No presets yet")
            empty.setEnabled(False)
            return
        for preset in presets:
            action = self.presets_menu.addAction(preset["name"])
            action.triggered.connect(lambda _=False, pid=preset["id"]: self.ctrl.apply_preset(pid))


class FocusGateApplication:
    def __init__(self, argv: list[str], start_hidden: bool = False) -> None:
        set_app_user_model_id(APP_USER_MODEL_ID)
        self.qapp = QApplication(argv)
        self.qapp.setApplicationName(APP_NAME)
        self.qapp.setApplicationDisplayName(APP_NAME)
        self.qapp.setApplicationVersion(__version__)
        self.qapp.setWindowIcon(app_icon())
        self.qapp.setQuitOnLastWindowClosed(False)
        self._wheel_guard = WheelGuard(self.qapp)
        self.qapp.installEventFilter(self._wheel_guard)

        self.ctrl = Controller()
        self.window = MainWindow(self.ctrl)
        self.overlay = NudgeOverlay()
        self.tray = TrayController(self.ctrl, self.window, self.quit)
        self._tray_hint_shown = False

        self.ctrl.notification.connect(self._on_notification)
        self.ctrl.navigate_requested.connect(self._navigate)
        self.ctrl.action_prompt.connect(self._on_action_prompt)
        self.overlay.clicked.connect(self.window.show_and_raise)
        self.overlay.action_chosen.connect(self._on_overlay_action)
        self._prompt_payload: dict | None = None
        self.window.hidden_to_tray.connect(self._on_hidden_to_tray)
        self.window.tick.connect(self.tray.refresh)
        self.ctrl.settings_imported.connect(self.window.reload_settings_pages)
        self.ctrl.update_available.connect(self._on_update_available)
        self.ctrl.update_downloaded.connect(self._on_update_downloaded)

        # Single instance: a second launch asks this copy to show its window, then exits.
        self._show_server = QLocalServer(self.qapp)
        self._show_server.newConnection.connect(self._on_instance_show)
        if not self._show_server.listen(INSTANCE_SOCKET_NAME):
            QLocalServer.removeServer(INSTANCE_SOCKET_NAME)
            self._show_server.listen(INSTANCE_SOCKET_NAME)

        self.ctrl.start_monitoring()
        if start_hidden:
            self.window.hide()
        else:
            self.window.show()
        QTimer.singleShot(400, self._maybe_onboard)
        QTimer.singleShot(2500, self._startup_update_check)

    # ------------------------------------------------------------------ slots
    def _on_instance_show(self) -> None:
        """Another FocusGate launch asked this running copy to show its window."""
        while self._show_server.hasPendingConnections():
            sock = self._show_server.nextPendingConnection()
            try:
                if sock.state() == QLocalSocket.ConnectedState:
                    sock.waitForReadyRead(300)
                    sock.readAll()
                sock.disconnectFromServer()
            except Exception:
                pass
        self.window.show_and_raise()

    def _maybe_onboard(self) -> None:
        if self.ctrl.config.onboarding_done:
            return
        dlg = SetupWizard(self.ctrl, self.window if self.window.isVisible() else None)
        dlg.exec()
        self.ctrl.finish_onboarding()
        if dlg.saved:
            self.window.reload_settings_pages()
            self.window.show_and_raise()
            self._navigate("dashboard")

    def _startup_update_check(self) -> None:
        """Check GitHub once at start. Offline or errors stay silent."""
        if not self.ctrl.config.onboarding_done:
            return
        self.ctrl.check_updates_async(startup=True)

    def _on_update_available(self, message: str, page_url: str, installer_url: str) -> None:
        # The window shows its own banner; a hidden window gets a tray notice.
        if not self.window.isVisible():
            self.tray.notify(
                f"{APP_NAME} update available",
                message + " Open FocusGate to install it.",
            )

    def _on_update_downloaded(self, path: str) -> None:
        """The installer is ready: start the helper, then exit so it can install."""
        try:
            launch_installer_and_restart(Path(path), Path(sys.executable), os.getpid())
        except Exception as exc:
            log.exception("Could not start the update installer")
            self.ctrl.update_failed.emit(f"Could not start the installer ({type(exc).__name__}).")
            return
        self.ctrl.shutdown()
        self.tray.tray.hide()
        self.overlay.hide()
        self.window.allow_close()
        self.window.close()
        self.qapp.quit()

    def _navigate(self, key: str) -> None:
        self.window.show_and_raise()
        self.window.navigate(key)

    def _on_notification(self, title: str, body: str, overlay: bool) -> None:
        actions = None
        on_action = None
        if title == "Back to work":
            app = str(self.ctrl.snapshot().get("current_app") or "")
            if app:
                actions = [("That was on-task", f"on_task:{app}"), ("OK", "dismiss")]
                on_action = self._on_toast_action
        ok = show_toast(title, body, actions=actions, on_action=on_action)
        if not ok:
            log.info("Toast unavailable for: %s", title)

    def _on_toast_action(self, key: str) -> None:
        if key.startswith("on_task:"):
            app = key.split(":", 1)[1].strip()
            if app:
                self.ctrl.add_feedback(app, "on_task", "From the notification")

    def _on_action_prompt(self, payload: dict) -> None:
        self._prompt_payload = dict(payload)
        self.overlay.show_action(payload)

    def _on_overlay_action(self, key: str) -> None:
        payload = self._prompt_payload or {}
        kind = payload.get("kind")
        app = str(payload.get("app") or "")
        if kind == "warning":
            if key == "close_now":
                self.ctrl.confirm_close_now()
            elif key == "on_task":
                self.ctrl.cancel_warning_on_task()
        elif kind == "nudge" and key == "on_task" and app:
            self.ctrl.add_feedback(app, "on_task", "From the nudge banner")
        self._prompt_payload = None

    def _on_hidden_to_tray(self) -> None:
        if self._tray_hint_shown:
            return
        self._tray_hint_shown = True
        self.tray.notify(
            f"{APP_NAME} is still running",
            "It keeps watching from the tray. Right-click the tray icon to pause or quit.",
        )

    def quit(self) -> None:
        try:
            if self.ctrl.quit_needs_passphrase():
                typed = ask_passphrase(self.window, "FocusGate is locked")
                if typed is None:
                    return
                ok, message = self.ctrl.approve_quit(typed)
                if not ok:
                    QMessageBox.warning(self.window, "FocusGate stays on", message)
                    return
        except Exception:
            log.exception("Quit check failed")
            return
        self.ctrl.shutdown()
        self.tray.tray.hide()
        self.overlay.hide()
        try:
            self._show_server.close()
        except Exception:
            pass
        self.window.allow_close()
        self.window.close()
        self.qapp.quit()


def run(argv: list[str], start_hidden: bool = False) -> int:
    guard = SingleInstance(INSTANCE_MUTEX)
    if not guard.acquired:
        # FocusGate is already running: ask it to show its window, then exit.
        qapp = QApplication(argv)
        socket = QLocalSocket()
        socket.connectToServer(INSTANCE_SOCKET_NAME)
        if socket.waitForConnected(700):
            socket.write(b"show")
            socket.flush()
            socket.waitForBytesWritten(700)
            socket.disconnectFromServer()
        qapp.quit()
        return 0
    app = FocusGateApplication(argv, start_hidden=start_hidden)
    code = app.qapp.exec()
    guard.release()
    return code
