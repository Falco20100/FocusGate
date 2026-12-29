"""Dialogs: proof of work, pause with friction, first-run welcome."""

from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
)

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
