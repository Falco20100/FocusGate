"""Top-most banner for nudges and close warnings, with action buttons."""

from __future__ import annotations

import time

from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPainterPath
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from .theme import ACCENT

_ACTION_STYLE = (
    "QPushButton { background: #FFFFFF; color: #111827; border: none; border-radius: 8px;"
    " padding: 6px 14px; font-weight: 700; font-size: 12px; }"
    "QPushButton:hover { background: #E0E7FF; }"
)


class NudgeOverlay(QWidget):
    clicked = Signal()
    action_chosen = Signal(str)

    def __init__(self) -> None:
        super().__init__(None)
        self.setWindowFlags(
            Qt.FramelessWindowHint | Qt.Tool | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setFixedSize(620, 112)
        self.setCursor(Qt.PointingHandCursor)
        self._deadline: float | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 16, 26, 16)
        layout.setSpacing(4)
        self.title = QLabel("Back to work")
        self.title.setStyleSheet("color: #FFFFFF; font-size: 13px; font-weight: 800; background: transparent;")
        self.body = QLabel("")
        self.body.setWordWrap(True)
        self.body.setStyleSheet("color: #EEF2FF; font-size: 14px; background: transparent;")
        layout.addWidget(self.title)
        layout.addWidget(self.body)

        self.countdown = QLabel("")
        self.countdown.setStyleSheet("color: #C7D2FE; font-size: 12px; font-weight: 700; background: transparent;")
        layout.addWidget(self.countdown)

        self.button_row = QHBoxLayout()
        self.button_row.setSpacing(8)
        self.button_row.addStretch(1)
        layout.addLayout(self.button_row)
        self._buttons: list[QPushButton] = []

        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self.hide)
        self._tick_timer = QTimer(self)
        self._tick_timer.setInterval(200)
        self._tick_timer.timeout.connect(self._tick)

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(QRectF(2, 2, self.width() - 4, self.height() - 4), 16, 16)
        painter.fillPath(path, QColor(17, 24, 39, 242))
        bar = QPainterPath()
        bar.addRoundedRect(QRectF(2, 2, 10, self.height() - 4), 5, 5)
        painter.fillPath(bar, QColor(ACCENT))
        painter.end()

    def _place(self) -> None:
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            geo = screen.availableGeometry()
            self.move(geo.x() + (geo.width() - self.width()) // 2, geo.y() + 24)
        self.show()
        self.raise_()

    def _clear_buttons(self) -> None:
        for btn in self._buttons:
            self.button_row.removeWidget(btn)
            btn.hide()
            btn.setParent(None)
            btn.deleteLater()
        self._buttons = []

    def _set_buttons(self, specs: list[tuple[str, str]]) -> None:
        self._clear_buttons()
        for label, key in specs:
            btn = QPushButton(label)
            btn.setStyleSheet(_ACTION_STYLE)
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda _=False, k=key: self._chosen(k))
            self.button_row.insertWidget(self.button_row.count() - 1, btn)
            self._buttons.append(btn)
        self.setFixedHeight(160 if specs else 112)
        self.layout().activate()

    def _chosen(self, key: str) -> None:
        self._stop_timers()
        self.hide()
        self.action_chosen.emit(key)

    def _stop_timers(self) -> None:
        self._hide_timer.stop()
        self._tick_timer.stop()
        self._deadline = None

    def show_message(self, title: str, body: str, seconds: int = 8) -> None:
        self._stop_timers()
        self._set_buttons([])
        self.title.setText(title)
        self.body.setText(body)
        self.countdown.setText("")
        self._place()
        self._hide_timer.start(max(1, seconds) * 1000)

    def show_action(self, payload: dict) -> None:
        """Show a nudge or a close warning with buttons from the engine payload."""
        self._stop_timers()
        kind = str(payload.get("kind", "nudge"))
        title = str(payload.get("title", "Back to work"))
        body = str(payload.get("body", ""))
        seconds = int(payload.get("seconds", 8) or 8)
        self.title.setText(title)
        self.body.setText(body)
        if kind == "warning":
            self._set_buttons([("Close now", "close_now"), ("That was on-task", "on_task")])
            self._deadline = time.time() + max(1, seconds)
            self.countdown.setText(f"Closes in {max(1, seconds)} s")
            self._place()
            self._tick_timer.start()
        else:
            self._set_buttons([("That was on-task", "on_task"), ("OK", "dismiss")])
            self.countdown.setText("Was this verdict wrong? Tell FocusGate and it learns that app.")
            self._place()
            self._hide_timer.start(max(1, seconds) * 1000)

    def _tick(self) -> None:
        if self._deadline is None:
            self._tick_timer.stop()
            return
        left = self._deadline - time.time()
        if left <= 0:
            self._stop_timers()
            self.hide()
            return
        self.countdown.setText(f"Closes in {int(left + 0.999)} s")

    def mousePressEvent(self, event) -> None:  # noqa: N802
        self._stop_timers()
        self.hide()
        self.clicked.emit()
