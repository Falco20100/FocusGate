"""Privacy and system settings page."""

from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ... import APP_NAME, __version__
from ..widgets import Card, PageHeader, Toggle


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
            "state.json (progress, timers), history.jsonl (metadata only: nudges, pauses, proofs), "
            "focusgate.db (your context form, per-app check counts, feedback rules), "
            "proofs\\ (files you attached), logs\\ (diagnostics, no keys or screen content). "
            "Screenshots are never stored. Titles and OCR text are not stored."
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
        backup_card = Card("Backup", "Move your settings to another PC. API keys are never exported.")
        row3 = QHBoxLayout()
        export_btn = QPushButton("Export settings...")
        export_btn.clicked.connect(self._export)
        row3.addWidget(export_btn)
        import_btn = QPushButton("Import settings...")
        import_btn.clicked.connect(self._import)
        row3.addWidget(import_btn)
        row3.addStretch(1)
        backup_card.body.addLayout(row3)
        self.backup_msg = QLabel("")
        self.backup_msg.setObjectName("hint")
        self.backup_msg.setWordWrap(True)
        backup_card.body.addWidget(self.backup_msg)
        root.addWidget(backup_card)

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
        root.addWidget(about_card)
        root.addStretch(1)

        self.startup_toggle.blockSignals(True)
        self.startup_toggle.setChecked(bool(self.ctrl.config.system.start_with_windows))
        self.startup_toggle._update_text(self.startup_toggle.isChecked())
        self.startup_toggle.blockSignals(False)

    # ------------------------------------------------------------------ actions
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

    def refresh(self) -> None:
        value = bool(self.ctrl.config.system.start_with_windows)
        if self.startup_toggle.isChecked() != value:
            self.startup_toggle.blockSignals(True)
            self.startup_toggle.setChecked(value)
            self.startup_toggle._update_text(value)
            self.startup_toggle.blockSignals(False)
