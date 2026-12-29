"""Dialogs: proof of work, pause with friction, first-run welcome."""

from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
)

from ..core.models import PRESETS, ProviderConfig
from ..core.state import MIN_NOTE_CHARS, MIN_PAUSE_REASON_CHARS, PAUSE_CHOICES_MIN


class ProofDialog(QDialog):
    """'I finished my task': a note plus an optional local file."""

    def __init__(self, parent=None, goal_reached: bool = False) -> None:
        super().__init__(parent)
        self.setWindowTitle("I finished my task")
        self.setMinimumWidth(460)
        self._proof_path: str | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(10)

        title = QLabel("Claim your break")
        title.setStyleSheet("font-size: 17px; font-weight: 700;")
        layout.addWidget(title)

        if goal_reached:
            intro = "You reached your study goal. Write a short note, then start your break."
        else:
            intro = (
                "Your goal is not reached yet. Write what you finished and, if you can, "
                "attach proof (a photo of the page, a saved file, a screenshot of the result)."
            )
        lbl = QLabel(intro)
        lbl.setWordWrap(True)
        lbl.setObjectName("muted")
        layout.addWidget(lbl)

        self.note = QPlainTextEdit()
        self.note.setPlaceholderText("What did you finish? e.g. Finished exercises 1-12 in chapter 3")
        self.note.setFixedHeight(84)
        layout.addWidget(self.note)

        file_row = QHBoxLayout()
        self.file_label = QLabel("No file attached (optional)")
        self.file_label.setObjectName("muted")
        self.file_label.setWordWrap(True)
        file_row.addWidget(self.file_label, 1)
        attach = QPushButton("Attach file...")
        attach.clicked.connect(self._attach)
        file_row.addWidget(attach)
        self.clear_btn = QPushButton("Clear")
        self.clear_btn.clicked.connect(self._clear_file)
        self.clear_btn.setEnabled(False)
        file_row.addWidget(self.clear_btn)
        layout.addLayout(file_row)

        hint = QLabel("The note and file stay on this PC in your local data folder. Nothing is uploaded.")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        self.ok_btn = QPushButton("Start my break")
        self.ok_btn.setObjectName("primary")
        self.ok_btn.setDefault(True)
        self.ok_btn.setEnabled(False)
        self.ok_btn.clicked.connect(self.accept)
        buttons.addWidget(self.ok_btn)
        layout.addLayout(buttons)

        self.note.textChanged.connect(self._validate)
        self.note.setFocus()

    def _validate(self) -> None:
        text = self.note.toPlainText().strip()
        self.ok_btn.setEnabled(len(text) >= MIN_NOTE_CHARS)
        if not self.goal_reached_text_ok(text):
            return

    def goal_reached_text_ok(self, text: str) -> bool:
        return True

    def _attach(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Choose a proof file")
        if path:
            self._proof_path = path
            self.file_label.setText(f"Attached: {os.path.basename(path)}")
            self.clear_btn.setEnabled(True)

    def _clear_file(self) -> None:
        self._proof_path = None
        self.file_label.setText("No file attached (optional)")
        self.clear_btn.setEnabled(False)

    def result_data(self) -> tuple[str, str | None]:
        return self.note.toPlainText().strip(), self._proof_path


class PauseDialog(QDialog):
    """Pause with friction: choose a fixed length and type a reason."""

    def __init__(self, parent=None, minutes: int = 15) -> None:
        super().__init__(parent)
        self.setWindowTitle("Pause monitoring")
        self.setMinimumWidth(420)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(10)

        title = QLabel("Pause monitoring")
        title.setStyleSheet("font-size: 17px; font-weight: 700;")
        layout.addWidget(title)

        intro = QLabel(
            "Paused time does not count as study time. The pause ends by itself when the timer runs out."
        )
        intro.setWordWrap(True)
        intro.setObjectName("muted")
        layout.addWidget(intro)

        self.combo = QComboBox()
        for m in PAUSE_CHOICES_MIN:
            self.combo.addItem(f"{m} minutes", m)
        idx = self.combo.findData(minutes)
        if idx >= 0:
            self.combo.setCurrentIndex(idx)
        layout.addWidget(QLabel("Pause length"))
        layout.addWidget(self.combo)

        layout.addWidget(QLabel("Why do you need to pause?"))
        self.reason = QLineEdit()
        self.reason.setPlaceholderText("e.g. I need to answer a message from my teacher")
        layout.addWidget(self.reason)

        self.hint = QLabel(f"Type at least {MIN_PAUSE_REASON_CHARS} characters. The reason is saved in your history.")
        self.hint.setObjectName("hint")
        self.hint.setWordWrap(True)
        layout.addWidget(self.hint)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        self.ok_btn = QPushButton("Pause")
        self.ok_btn.setObjectName("primary")
        self.ok_btn.setEnabled(False)
        self.ok_btn.clicked.connect(self.accept)
        buttons.addWidget(self.ok_btn)
        layout.addLayout(buttons)

        self.reason.textChanged.connect(self._validate)
        self.reason.setFocus()

    def _validate(self) -> None:
        ok = len(" ".join(self.reason.text().split())) >= MIN_PAUSE_REASON_CHARS
        self.ok_btn.setEnabled(ok)
        self.hint.setObjectName("hint" if ok or not self.reason.text() else "error")
        self.hint.style().unpolish(self.hint)
        self.hint.style().polish(self.hint)

    def result_data(self) -> tuple[int, str]:
        return int(self.combo.currentData()), self.reason.text().strip()


class WelcomeDialog(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Welcome to FocusGate")
        self.setMinimumWidth(500)
        self.goto_provider = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 18)
        layout.setSpacing(10)

        title = QLabel("Welcome to FocusGate")
        title.setStyleSheet("font-size: 20px; font-weight: 800;")
        layout.addWidget(title)

        text = QLabel(
            "FocusGate watches your screen at random intervals and asks an AI model if you "
            "are on task. When you get distracted, it closes the distracting window and "
            "nudges you back to work. Verified study time fills your goal; when the goal "
            "is done, you unlock a break.\n\n"
            "1.  Set your AI provider (local Ollama or any cloud API) and press Test Connection.\n"
            "2.  Check the rules: check interval, blocked apps, study goal and break length.\n"
            "3.  Press Start on the dashboard and study.\n\n"
            "Screenshots stay in memory only. Settings and your API key stay on this PC."
        )
        text.setWordWrap(True)
        layout.addWidget(text)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        later = QPushButton("Later")
        later.clicked.connect(self.reject)
        buttons.addWidget(later)
        go = QPushButton("Set up AI provider")
        go.setObjectName("primary")
        go.clicked.connect(self._go)
        buttons.addWidget(go)
        layout.addLayout(buttons)

    def _go(self) -> None:
        self.goto_provider = True
        self.accept()


class SetupWizard(QDialog):
    """First-run setup: choose a provider, test it, and see the input mode."""

    def __init__(self, ctrl, parent=None) -> None:
        super().__init__(parent)
        self.ctrl = ctrl
        self.saved = False
        self._testing = False
        self.setWindowTitle("FocusGate setup")
        self.setMinimumWidth(520)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 18)
        layout.setSpacing(8)

        title = QLabel("Welcome to FocusGate")
        title.setStyleSheet("font-size: 20px; font-weight: 800;")
        layout.addWidget(title)
        intro = QLabel(
            "Two steps: connect an AI provider, then study. FocusGate checks your screen at "
            "random times, closes distractions and keeps your study time honest."
        )
        intro.setWordWrap(True)
        intro.setObjectName("muted")
        layout.addWidget(intro)

        layout.addWidget(QLabel("Provider"))
        self.preset = QComboBox()
        for key, preset in PRESETS.items():
            self.preset.addItem(preset.label, key)
        self.preset.currentIndexChanged.connect(self._preset_changed)
        layout.addWidget(self.preset)

        layout.addWidget(QLabel("Base URL (leave empty for the official cloud API)"))
        self.base_url = QLineEdit()
        layout.addWidget(self.base_url)

        layout.addWidget(QLabel("API key (not needed for local providers)"))
        self.api_key = QLineEdit()
        self.api_key.setEchoMode(QLineEdit.Password)
        layout.addWidget(self.api_key)

        layout.addWidget(QLabel("Model name"))
        self.model = QLineEdit()
        layout.addWidget(self.model)

        self.mode_hint = QLabel("")
        self.mode_hint.setObjectName("hint")
        self.mode_hint.setWordWrap(True)
        layout.addWidget(self.mode_hint)
        self.model.textChanged.connect(self._update_hint)

        self.result = QLabel("")
        self.result.setWordWrap(True)
        self.result.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.result.hide()
        layout.addWidget(self.result)

        hint = QLabel(
            "Screenshots stay in memory only. With a local provider, nothing leaves this PC."
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        self.test_btn = QPushButton("Test Connection")
        self.test_btn.clicked.connect(self._test)
        buttons.addWidget(self.test_btn)
        buttons.addStretch(1)
        self.skip_btn = QPushButton("Skip for now")
        self.skip_btn.clicked.connect(self.reject)
        buttons.addWidget(self.skip_btn)
        self.save_btn = QPushButton("Save and finish")
        self.save_btn.setObjectName("primary")
        self.save_btn.clicked.connect(self._save)
        buttons.addWidget(self.save_btn)
        layout.addLayout(buttons)

        self.ctrl.test_finished.connect(self._on_test_ok)
        self.ctrl.test_failed.connect(self._on_test_fail)

        current = self.ctrl.config.provider
        idx = self.preset.findData(current.preset)
        if idx >= 0:
            self.preset.setCurrentIndex(idx)
        self._preset_changed()
        if current.preset != "ollama" or current.model != "llama3.2":
            self.base_url.setText(current.base_url)
            self.model.setText(current.model)
            self._update_hint()

    def _preset_changed(self, _index: int = 0) -> None:
        key = self.preset.currentData()
        preset = PRESETS[key]
        self.base_url.setText(preset.base_url)
        self.base_url.setPlaceholderText(preset.base_url or "Provider default endpoint")
        self.model.setText(preset.model_placeholder)
        if preset.needs_key:
            self.api_key.setPlaceholderText("Paste your API key here")
        elif preset.is_local:
            self.api_key.setPlaceholderText("Not needed for local providers")
        else:
            self.api_key.setPlaceholderText("API key if your server needs one")
        self._update_hint()

    def _update_hint(self) -> None:
        from ..ai.runtime import looks_multimodal

        model = self.model.text().strip()
        if not model:
            self.mode_hint.setText("")
            return
        if looks_multimodal(model):
            self.mode_hint.setText("Input mode: Auto will use Vision (the screenshot is sent to the model).")
        else:
            self.mode_hint.setText(
                "Input mode: Auto will read the screen text with Windows OCR, or use the window title. "
                "This model name looks text-only; pick Vision on the AI Provider page if your model takes images."
            )

    def _provider(self) -> ProviderConfig | None:
        try:
            return ProviderConfig(
                preset=self.preset.currentData(),
                base_url=self.base_url.text().strip(),
                model=self.model.text().strip(),
                input_mode="auto",
            )
        except Exception as exc:
            self._show(str(exc), ok=False)
            return None

    def _key(self) -> str:
        typed = self.api_key.text().strip()
        return typed or self.ctrl.secrets.get_api_key()

    def _test(self) -> None:
        if self._testing:
            return
        provider = self._provider()
        if provider is None:
            return
        if not provider.model:
            self._show("Enter a model name first.", ok=False)
            return
        self._testing = True
        self.test_btn.setEnabled(False)
        self.test_btn.setText("Testing...")
        self._show("Sending a test request. Local models can take 10-30 seconds.", ok=None)
        self.ctrl.test_connection_async(provider, self._key())

    def _on_test_ok(self, result: dict) -> None:
        if not self.isVisible():
            return
        self._testing = False
        self.test_btn.setEnabled(True)
        self.test_btn.setText("Test Connection")
        self._show(
            f"Connection OK in {result.get('latency_ms', 0) / 1000:.1f} s. "
            f"Model: {result.get('model')}, input mode: {result.get('mode')}.",
            ok=True,
        )

    def _on_test_fail(self, error: str) -> None:
        if not self.isVisible():
            return
        self._testing = False
        self.test_btn.setEnabled(True)
        self.test_btn.setText("Test Connection")
        self._show(f"Connection failed. {error}", ok=False)

    def _show(self, text: str, ok: bool | None) -> None:
        self.result.setText(text)
        if ok is True:
            style = "background: #DCFCE7; color: #166534; border-radius: 8px; padding: 8px 10px;"
        elif ok is False:
            style = "background: #FEE2E2; color: #991B1B; border-radius: 8px; padding: 8px 10px;"
        else:
            style = "background: #E0F2FE; color: #075985; border-radius: 8px; padding: 8px 10px;"
        self.result.setStyleSheet(style)
        self.result.show()

    def _save(self) -> None:
        provider = self._provider()
        if provider is None:
            return
        if not provider.model:
            self._show("Enter a model name first.", ok=False)
            return
        ok, message = self.ctrl.save_provider(provider, self.api_key.text())
        if not ok:
            self._show(message, ok=False)
            return
        self.saved = True
        self.accept()


def ask_passphrase(parent, title: str = "Passphrase") -> str | None:
    """Ask for the commitment passphrase. Returns None when the user cancels."""
    text, ok = QInputDialog.getText(
        parent, title, "Type your passphrase:", QLineEdit.Password,
    )
    return text if ok else None
