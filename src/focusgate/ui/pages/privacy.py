"""Privacy and system settings page."""

from __future__ import annotations

import os
import time

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ... import APP_NAME, __version__
from ..dialogs import ask_passphrase
from ..widgets import Card, ListEditor, PageHeader, Toggle, form_row


class PrivacyPage(QWidget):
    def __init__(self, ctrl, parent=None) -> None:
        super().__init__(parent)
        self.ctrl = ctrl
        self.setObjectName("page")

        outer = QVBoxLayout(self)
        outer.setContentsMargins(28, 22, 28, 22)
        outer.setSpacing(12)
        outer.addWidget(PageHeader(
            "Privacy & System",
            "Local first: settings, history and keys stay on this Windows account.",
        ))
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        content = QWidget()
        content.setObjectName("scrollContent")
        root = QVBoxLayout(content)
        root.setContentsMargins(0, 0, 8, 8)
        root.setSpacing(14)
        scroll.setWidget(content)
        outer.addWidget(scroll, 1)

        # ---------------------------------------------------------- data
        data_card = Card("Your data", "Nothing is sent to a FocusGate server. There is no telemetry and no account.")
        path_row = QHBoxLayout()
        self.path_label = QLabel(str(self.ctrl.data_dir()))
        self.path_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.path_label.setStyleSheet("background: #F9FAFB; border: 1px solid #E5E7EB; border-radius: 8px; padding: 7px 10px;")
        path_row.addWidget(self.path_label, 1)
        open_btn = QPushButton("Open folder")
        open_btn.clicked.connect(self._open_folder)
        path_row.addWidget(open_btn)
        clear_btn = QPushButton("Clear history")
        clear_btn.setObjectName("danger")
        clear_btn.clicked.connect(self._clear_history)
        path_row.addWidget(clear_btn)
        data_card.body.addLayout(path_row)
        stored = QLabel(
            "Stored files: config.json (settings), secrets.dat (API key, encrypted with Windows DPAPI), "
            "state.json (progress, timers), history.jsonl (metadata only: nudges, pauses, proofs, bypasses), "
            "focusgate.db (your context form, feedback rules, study presets, per-app check counts and focus time), "
            "proofs\\ (files you attached), logs\\ (diagnostics, no keys or screen content). "
            "Screenshots are never stored. Titles, tab addresses and OCR text are not stored."
        )
        stored.setObjectName("hint")
        stored.setWordWrap(True)
        data_card.body.addWidget(stored)
        root.addWidget(data_card)

        # ---------------------------------------------------------- screenshots
        shot_card = Card("Screenshots")
        row = QHBoxLayout()
        lbl_box = QVBoxLayout()
        lbl = QLabel("Never save raw screenshots")
        lbl.setStyleSheet("font-weight: 700;")
        lbl_box.addWidget(lbl)
        desc = QLabel(
            "Always on in this version. A check takes one downscaled JPEG into memory, sends it to your "
            "chosen AI provider (or only to a local model), and discards it right after the answer. "
            "No screenshot is ever written to disk, logged, or uploaded to FocusGate."
        )
        desc.setWordWrap(True)
        desc.setObjectName("muted")
        lbl_box.addWidget(desc)
        row.addLayout(lbl_box, 1)
        self.shots_toggle = Toggle(True)
        self.shots_toggle.setEnabled(False)
        self.shots_toggle.setStyleSheet(
            "background: #4F46E5; border: 1px solid #4F46E5; color: #FFFFFF;"
        )
        row.addWidget(self.shots_toggle)
        shot_card.body.addLayout(row)
        root.addWidget(shot_card)

        # ---------------------------------------------------------- private windows
        private_card = Card(
            "Private apps and sites",
            "FocusGate never takes a screenshot of these and never sends them to the AI provider. "
            "They count as neutral: no close, no study credit. Matching apps use process names (bank.exe); sites use domains (mybank.com).",
        )
        priv_row = QHBoxLayout()
        priv_row.setSpacing(14)
        pa_col = QVBoxLayout()
        pa_lbl = QLabel("Private apps")
        pa_lbl.setStyleSheet("font-weight: 600;")
        pa_col.addWidget(pa_lbl)
        self.private_apps = ListEditor(placeholder="e.g. bank.exe, keepass.exe", hint="Process names ending in .exe.")
        pa_col.addWidget(self.private_apps)
        priv_row.addLayout(pa_col, 1)
        ps_col = QVBoxLayout()
        ps_lbl = QLabel("Private sites")
        ps_lbl.setStyleSheet("font-weight: 600;")
        ps_col.addWidget(ps_lbl)
        self.private_sites = ListEditor(placeholder="e.g. mybank.com, web.whatsapp.com", hint="Domains or URL parts.")
        ps_col.addWidget(self.private_sites)
        priv_row.addLayout(ps_col, 1)
        private_card.body.addLayout(priv_row)
        priv_btn_row = QHBoxLayout()
        save_priv = QPushButton("Save private lists")
        save_priv.setObjectName("primary")
        save_priv.clicked.connect(self._save_private)
        priv_btn_row.addWidget(save_priv)
        self.private_msg = QLabel("")
        self.private_msg.setObjectName("hint")
        self.private_msg.setWordWrap(True)
        priv_btn_row.addWidget(self.private_msg, 1)
        private_card.body.addLayout(priv_btn_row)
        root.addWidget(private_card)

        # ---------------------------------------------------------- browser extension
        browser_card = Card(
            "Browser extension",
            "The FocusGate browser extension tells FocusGate the address and title of the active tab on this PC. "
            "Then blocked title words and the AI can judge the real site, not only the window title.",
        )
        b_row = QHBoxLayout()
        b_lbl = QLabel("Local bridge on 127.0.0.1. It does not touch the internet, and it keeps only the newest report in memory.")
        b_lbl.setWordWrap(True)
        b_lbl.setObjectName("muted")
        b_row.addWidget(b_lbl, 1)
        self.bridge_toggle = Toggle(True)
        self.bridge_toggle.toggled.connect(self._toggle_bridge)
        b_row.addWidget(self.bridge_toggle)
        browser_card.body.addLayout(b_row)
        self.bridge_status = QLabel("")
        self.bridge_status.setObjectName("hint")
        self.bridge_status.setWordWrap(True)
        browser_card.body.addWidget(self.bridge_status)
        root.addWidget(browser_card)

        # ---------------------------------------------------------- commitment lock
        lock_card = Card(
            "Commitment lock",
            "When the lock is on, pause and break unlock ask for your passphrase, and each use goes into the bypass log below. "
            "Keep the passphrase somewhere you cannot reach with one click.",
        )
        l_row = QHBoxLayout()
        l_row.setSpacing(8)
        self.lock_status = QLabel("")
        self.lock_status.setStyleSheet("font-weight: 700;")
        l_row.addWidget(self.lock_status, 1)
        self.pass_edit = QLineEdit()
        self.pass_edit.setEchoMode(QLineEdit.Password)
        l_row.addWidget(self.pass_edit, 1)
        self.lock_btn = QPushButton("Turn on lock")
        self.lock_btn.setObjectName("primary")
        self.lock_btn.clicked.connect(self._lock_action)
        l_row.addWidget(self.lock_btn)
        lock_card.body.addLayout(l_row)
        self.lock_msg = QLabel("")
        self.lock_msg.setWordWrap(True)
        lock_card.body.addWidget(self.lock_msg)
        q_row = QHBoxLayout()
        q_row.setSpacing(14)
        self.quit_toggle = Toggle(True)
        self.quit_toggle.toggled.connect(lambda checked: self._set_flag("quit_protection", checked, "quit_msg"))
        q_row.addWidget(form_row(
            "Ask for the passphrase to quit", self.quit_toggle,
            "While the lock is on and a session is running, Quit (tray or window) needs the passphrase. A wrong or cancelled quit is logged as a bypass.",
        ), 1)
        lock_card.body.addLayout(q_row)
        w_row = QHBoxLayout()
        w_row.setSpacing(14)
        self.watchdog_toggle = Toggle(True)
        self.watchdog_toggle.toggled.connect(lambda checked: self._set_flag("watchdog_enabled", checked, "quit_msg"))
        w_row.addWidget(form_row(
            "Restart FocusGate if it is stopped while locked", self.watchdog_toggle,
            "A small watchdog process restarts FocusGate in the tray if the app is closed by Task Manager or crashes during a locked session. A quit with the passphrase stops it cleanly.",
        ), 1)
        lock_card.body.addLayout(w_row)
        self.quit_msg = QLabel("")
        self.quit_msg.setObjectName("hint")
        self.quit_msg.setWordWrap(True)
        lock_card.body.addWidget(self.quit_msg)
        bypass_cap = QLabel("Bypass log (newest first)")
        bypass_cap.setObjectName("hint")
        lock_card.body.addWidget(bypass_cap)
        self.bypass_list = QListWidget()
        self.bypass_list.setMaximumHeight(98)
        lock_card.body.addWidget(self.bypass_list)
        root.addWidget(lock_card)

        # ---------------------------------------------------------- system
        sys_card = Card("Windows")
        row2 = QHBoxLayout()
        lbl_box2 = QVBoxLayout()
        lbl2 = QLabel("Start with Windows")
        lbl2.setStyleSheet("font-weight: 700;")
        lbl_box2.addWidget(lbl2)
        desc2 = QLabel("Start FocusGate hidden in the tray when you sign in. Uses the per-user Run key (no admin rights).")
        desc2.setWordWrap(True)
        desc2.setObjectName("muted")
        lbl_box2.addWidget(desc2)
        row2.addLayout(lbl_box2, 1)
        self.startup_toggle = Toggle(False)
        self.startup_toggle.toggled.connect(self._toggle_startup)
        row2.addWidget(self.startup_toggle)
        sys_card.body.addLayout(row2)
        root.addWidget(sys_card)

        # ---------------------------------------------------------- backup
        backup_card = Card(
            "Backup",
            "Move everything to another PC: settings, context form, feedback, study presets and habits. API keys are never exported.",
        )
        row3 = QHBoxLayout()
        export_btn = QPushButton("Export all data...")
        export_btn.clicked.connect(self._export)
        row3.addWidget(export_btn)
        import_btn = QPushButton("Import all data...")
        import_btn.clicked.connect(self._import)
        row3.addWidget(import_btn)
        row3.addStretch(1)
        backup_card.body.addLayout(row3)
        self.backup_msg = QLabel("")
        self.backup_msg.setObjectName("hint")
        self.backup_msg.setWordWrap(True)
        backup_card.body.addWidget(self.backup_msg)
        root.addWidget(backup_card)

        # ---------------------------------------------------------- reset to defaults
        reset_card = Card(
            "Reset to defaults",
            "Factory reset this app: all settings, both API keys, your study context, feedback, "
            "study presets, learning data, study progress and history are deleted. This cannot be undone.",
        )
        r_row = QHBoxLayout()
        reset_btn = QPushButton("Reset app to defaults...")
        reset_btn.setObjectName("danger")
        reset_btn.clicked.connect(self._reset_defaults)
        r_row.addWidget(reset_btn)
        self.reset_msg = QLabel("")
        self.reset_msg.setObjectName("hint")
        self.reset_msg.setWordWrap(True)
        r_row.addWidget(self.reset_msg, 1)
        reset_card.body.addLayout(r_row)
        root.addWidget(reset_card)

        # ---------------------------------------------------------- about
        about_card = Card("About")
        about = QLabel(
            f"{APP_NAME} {__version__} - open-source focus blocker for Windows 10/11.\n"
            "License: MIT. AI layer: tinyllm (MIT) by Othmane Zoheir, with LiteLLM for provider access.\n"
            "Not a security product: it supports self-management, it cannot stop an administrator."
        )
        about.setWordWrap(True)
        about.setObjectName("muted")
        about_card.body.addWidget(about)
        upd_row = QHBoxLayout()
        self.update_btn = QPushButton("Check for updates")
        self.update_btn.clicked.connect(self._check_updates)
        upd_row.addWidget(self.update_btn)
        self.update_now_btn = QPushButton("Update now")
        self.update_now_btn.setObjectName("primary")
        self.update_now_btn.clicked.connect(self._update_now)
        self.update_now_btn.setVisible(False)
        upd_row.addWidget(self.update_now_btn)
        self.update_label = QLabel("")
        self.update_label.setObjectName("hint")
        self.update_label.setWordWrap(True)
        upd_row.addWidget(self.update_label, 1)
        about_card.body.addLayout(upd_row)
        root.addWidget(about_card)
        self.ctrl.update_result.connect(self._on_update_result)
        self.ctrl.update_available.connect(self._on_update_available)
        self.ctrl.update_progress.connect(self._on_update_progress)
        self.ctrl.update_failed.connect(self._on_update_failed)
        root.addStretch(1)

        self.startup_toggle.blockSignals(True)
        self.startup_toggle.setChecked(bool(self.ctrl.config.system.start_with_windows))
        self.startup_toggle._update_text(self.startup_toggle.isChecked())
        self.startup_toggle.blockSignals(False)
        self.private_apps.set_values(self.ctrl.config.rules.private_apps)
        self.private_sites.set_values(self.ctrl.config.rules.private_sites)
        self.quit_toggle.blockSignals(True)
        self.quit_toggle.setChecked(bool(self.ctrl.config.system.quit_protection))
        self.quit_toggle._update_text(self.quit_toggle.isChecked())
        self.quit_toggle.blockSignals(False)
        self.watchdog_toggle.blockSignals(True)
        self.watchdog_toggle.setChecked(bool(self.ctrl.config.system.watchdog_enabled))
        self.watchdog_toggle._update_text(self.watchdog_toggle.isChecked())
        self.watchdog_toggle.blockSignals(False)

    # ------------------------------------------------------------------ actions
    def _save_private(self) -> None:
        ok, message = self.ctrl.update_rule_fields(
            private_apps=self.private_apps.values(), private_sites=self.private_sites.values()
        )
        self.private_msg.setText(
            "Private lists saved. These apps and sites are never screenshotted or sent to the AI."
            if ok else message
        )
        self.private_msg.setStyleSheet("color: #166534; font-weight: 600;" if ok else "color: #B91C1C; font-weight: 600;")
        if ok:
            self.ctrl.settings_imported.emit()

    def _set_flag(self, field: str, checked: bool, label_name: str) -> None:
        if not hasattr(self, label_name):
            return
        ok, message = self.ctrl.set_system_flag(field, bool(checked))
        label = getattr(self, label_name)
        label.setText(message if ok else message)
        label.setStyleSheet("color: #166534; font-weight: 600;" if ok else "color: #B91C1C; font-weight: 600;")

    def _check_updates(self) -> None:
        self.update_btn.setEnabled(False)
        self.update_label.setText("Checking GitHub for the newest release...")
        self.ctrl.check_updates_async()

    def _on_update_result(self, message: str) -> None:
        self.update_btn.setEnabled(True)
        self.update_label.setText(message)

    def _on_update_available(self, message: str, page_url: str, installer_url: str) -> None:
        self.update_now_btn.setVisible(bool(installer_url))
        self.update_now_btn.setEnabled(bool(installer_url))

    def _update_now(self) -> None:
        passphrase = ""
        if self.ctrl.update_needs_passphrase():
            typed = ask_passphrase(self, "Update is locked")
            if typed is None:
                return
            passphrase = typed
        ok, message = self.ctrl.start_update(passphrase)
        self.update_label.setText(message)
        if ok:
            self.update_now_btn.setEnabled(False)

    def _on_update_progress(self, message: str) -> None:
        self.update_label.setText(message)
        self.update_now_btn.setEnabled(False)

    def _on_update_failed(self, message: str) -> None:
        self.update_label.setText(f"Update failed: {message}")
        self.update_now_btn.setEnabled(True)

    def _open_folder(self) -> None:
        try:
            os.startfile(str(self.ctrl.data_dir()))  # noqa: S606
        except Exception as exc:
            self.backup_msg.setText(f"Could not open folder: {exc}")

    def _clear_history(self) -> None:
        answer = QMessageBox.question(
            self, "Clear history",
            "Delete the nudge log, pause log and proof notes? Settings and API key are kept.",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if answer == QMessageBox.Yes:
            self.ctrl.clear_history()
            self.backup_msg.setText("History cleared.")

    def _toggle_startup(self, checked: bool) -> None:
        self.ctrl.set_start_with_windows(bool(checked))

    def _toggle_bridge(self, checked: bool) -> None:
        self.ctrl.set_browser_bridge(bool(checked))
        self._update_bridge_status()

    def _update_bridge_status(self) -> None:
        status = self.ctrl.bridge_status()
        if not self.ctrl.config.system.browser_bridge_enabled:
            self.bridge_status.setText("Bridge is off. The extension cannot send tab addresses while this is off.")
            return
        if not status["running"]:
            self.bridge_status.setText(
                f"Bridge could not start on port {status['port']}. Another app may use that port."
            )
            return
        report = status.get("report")
        if report:
            age = max(0, int(time.time() - report["ts"]))
            self.bridge_status.setText(f"Connected. Last tab report {age} s ago: {report['url'][:120]}")
        else:
            self.bridge_status.setText(
                f"Listening on http://127.0.0.1:{status['port']}. Load the browser-extension folder as an "
                "unpacked extension in Chrome or Edge (steps in README.md). No tab report yet."
            )

    def _lock_action(self) -> None:
        passphrase = self.pass_edit.text()
        if self.ctrl.lock_enabled():
            ok, message = self.ctrl.disable_lock(passphrase)
        else:
            ok, message = self.ctrl.set_lock(passphrase)
        self.pass_edit.clear()
        self.lock_msg.setText(message)
        self.lock_msg.setStyleSheet("color: #166534; font-weight: 600;" if ok else "color: #B91C1C; font-weight: 600;")
        self.refresh()

    def _reset_defaults(self) -> None:
        answer = QMessageBox.question(
            self, "Reset FocusGate to defaults",
            "Reset FocusGate to defaults?\n\n"
            "This deletes all settings, both API keys, your study context, feedback, study presets, "
            "learning data, study progress and history. This cannot be undone.",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        passphrase = ""
        if self.ctrl.lock_enabled():
            typed = ask_passphrase(self, "Reset is locked")
            if typed is None:
                return
            passphrase = typed
        ok, message = self.ctrl.reset_to_defaults(passphrase)
        self.reset_msg.setText(message)
        self.reset_msg.setStyleSheet(
            "color: #166534; font-weight: 600;" if ok else "color: #B91C1C; font-weight: 600;"
        )

    def _export(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Export settings", "focusgate-settings.json", "JSON files (*.json)")
        if not path:
            return
        try:
            self.ctrl.export_settings(path)
            self.backup_msg.setText(f"Settings exported to {path}")
        except Exception as exc:
            self.backup_msg.setText(f"Export failed: {exc}")

    def _import(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Import settings", "", "JSON files (*.json)")
        if not path:
            return
        try:
            self.ctrl.import_settings(path)
            self.backup_msg.setText("Settings imported. Open the other pages to see them.")
            self.refresh()
        except Exception as exc:
            self.backup_msg.setText(f"Import failed: {exc}")

    def reload_settings(self) -> None:
        """Load settings after an import or a change on another page (keeps unsaved edits otherwise)."""
        self.private_apps.set_values(self.ctrl.config.rules.private_apps)
        self.private_sites.set_values(self.ctrl.config.rules.private_sites)
        self.refresh()

    def refresh(self) -> None:
        value = bool(self.ctrl.config.system.start_with_windows)
        if self.startup_toggle.isChecked() != value:
            self.startup_toggle.blockSignals(True)
            self.startup_toggle.setChecked(value)
            self.startup_toggle._update_text(value)
            self.startup_toggle.blockSignals(False)
        bridge_on = bool(self.ctrl.config.system.browser_bridge_enabled)
        if self.bridge_toggle.isChecked() != bridge_on:
            self.bridge_toggle.blockSignals(True)
            self.bridge_toggle.setChecked(bridge_on)
            self.bridge_toggle._update_text(bridge_on)
            self.bridge_toggle.blockSignals(False)
        self._update_bridge_status()
        for toggle, value in (
            (self.quit_toggle, bool(self.ctrl.config.system.quit_protection)),
            (self.watchdog_toggle, bool(self.ctrl.config.system.watchdog_enabled)),
        ):
            if toggle.isChecked() != value:
                toggle.blockSignals(True)
                toggle.setChecked(value)
                toggle._update_text(value)
                toggle.blockSignals(False)
        locked = self.ctrl.lock_enabled()
        self.lock_status.setText("Lock is on." if locked else "Lock is off.")
        self.lock_btn.setText("Turn off lock" if locked else "Turn on lock")
        self.pass_edit.setPlaceholderText(
            "current passphrase to turn off" if locked else "new passphrase (at least 4 characters)"
        )
        entries = self.ctrl.history.recent(20, kind="bypass")
        self.bypass_list.clear()
        for entry in entries:
            when = time.strftime("%d %b %H:%M", time.localtime(entry.get("ts", 0)))
            self.bypass_list.addItem(f"{when}  {entry.get('action', '')}: {entry.get('reason', '')}")
        if not entries:
            self.bypass_list.addItem("No bypasses recorded.")
