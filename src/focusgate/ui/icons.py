"""In-app icons drawn with QPainter (no image files needed)."""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath, QPixmap

from .theme import ACCENT


def logo_pixmap(size: int = 64, badge: str | None = None) -> QPixmap:
    scale = 4
    s = size * scale
    pm = QPixmap(s, s)
    pm.fill(Qt.transparent)
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.Antialiasing)
    rect = QRectF(s * 0.05, s * 0.05, s * 0.9, s * 0.9)
    path = QPainterPath()
    path.addRoundedRect(rect, s * 0.24, s * 0.24)
    painter.fillPath(path, QColor(ACCENT))
    font = QFont("Segoe UI", int(s * 0.52))
    font.setBold(True)
    painter.setFont(font)
    painter.setPen(QColor("#FFFFFF"))
    painter.drawText(rect, Qt.AlignCenter, "F")
    if badge:
        r = s * 0.30
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor("#FFFFFF"))
        painter.drawEllipse(QRectF(s - r - s * 0.02, s - r - s * 0.02, r, r))
        painter.setBrush(QColor(badge))
        inner = s * 0.24
        painter.drawEllipse(QRectF(s - inner - s * 0.05, s - inner - s * 0.05, inner, inner))
    painter.end()
    return pm.scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation)


def app_icon(badge: str | None = None) -> QIcon:
    icon = QIcon()
    for size in (16, 24, 32, 48, 64, 128, 256):
        icon.addPixmap(logo_pixmap(size, badge))
    return icon
