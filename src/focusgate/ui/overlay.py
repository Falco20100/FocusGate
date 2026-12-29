"""Top-most nudge banner shown on distraction (optional, can be disabled)."""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPainterPath
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from .theme import ACCENT


class NudgeOverlay(QWidget):
    clicked = Signal()

    def __init__(self) -> None:
        super().__init__(None)
        self.setWindowFlags(
            Qt.FramelessWindowHint | Qt.Tool | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setFixedSize(600, 104)
        self.setCursor(Qt.PointingHandCursor)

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

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)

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

    def show_message(self, title: str, body: str, seconds: int = 8) -> None:
        self.title.setText(title)
        self.body.setText(body)
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            geo = screen.availableGeometry()
            self.move(geo.x() + (geo.width() - self.width()) // 2, geo.y() + 24)
        self.show()
        self.raise_()
        self._timer.start(seconds * 1000)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        self.hide()
        self.clicked.emit()
