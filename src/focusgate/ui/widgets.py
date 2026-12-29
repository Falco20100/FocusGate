"""Small reusable widgets: cards, toggles, list editors, page header."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractScrollArea,
    QAbstractSpinBox,
    QComboBox,
    QDial,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from .theme import STATE_COLORS, repolish


VALUE_WIDGETS = (QAbstractSpinBox, QComboBox, QSlider, QDial)


class WheelGuard(QObject):
    """Mouse wheel over a value field scrolls the page; it never changes the value.

    Spin boxes, drop-downs and sliders change their value on a wheel event, so a
    normal page scroll could silently change settings. This filter turns such a
    wheel event into a scroll of the nearest scroll area instead.
    """

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if event.type() != QEvent.Type.Wheel or not isinstance(obj, QWidget):
            return False
        owner = self._value_owner(obj)
        if owner is None:
            return False
        scroll = self._scroll_parent(owner)
        if scroll is not None:
            bar = scroll.verticalScrollBar()
            delta = event.pixelDelta().y()
            if not delta:
                steps = event.angleDelta().y() / 120.0
                delta = steps * bar.singleStep()
            if delta:
                bar.setValue(bar.value() - int(delta))
        event.ignore()
        return True

    @staticmethod
    def _value_owner(widget: QWidget) -> QWidget | None:
        current: QWidget | None = widget
        while current is not None:
            if isinstance(current, VALUE_WIDGETS):
                return current
            if isinstance(current, QAbstractScrollArea):
                return None
            current = current.parentWidget()
        return None

    @staticmethod
    def _scroll_parent(widget: QWidget) -> QScrollArea | None:
        current: QWidget | None = widget.parentWidget()
        while current is not None:
            if isinstance(current, QScrollArea):
                return current
            current = current.parentWidget()
        return None


class Card(QFrame):
    def __init__(self, title: str | None = None, subtitle: str | None = None, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("card")
        self.layout_v = QVBoxLayout(self)
        self.layout_v.setContentsMargins(20, 18, 20, 18)
        self.layout_v.setSpacing(10)
        if title:
            lbl = QLabel(title)
            lbl.setObjectName("cardTitle")
            self.layout_v.addWidget(lbl)
        if subtitle:
            sub = QLabel(subtitle)
            sub.setObjectName("hint")
            sub.setWordWrap(True)
            self.layout_v.addWidget(sub)
        self.body = QVBoxLayout()
        self.body.setSpacing(10)
        self.layout_v.addLayout(self.body)


class StatusPill(QLabel):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setAlignment(Qt.AlignCenter)
        self.set_state("monitoring", "Monitoring")

    def set_state(self, key: str, text: str) -> None:
        fg, bg = STATE_COLORS.get(key, STATE_COLORS["monitoring"])
        self.setText(f"●  {text}")
        self.setStyleSheet(
            f"background: {bg}; color: {fg}; border-radius: 12px; padding: 5px 12px;"
            "font-weight: 700; font-size: 12px;"
        )


class Toggle(QPushButton):
    """Checkable pill button that reads On / Off."""

    def __init__(self, checked: bool = False, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("toggle")
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setChecked(checked)
        self.toggled.connect(self._update_text)
        self._update_text(checked)

    def _update_text(self, checked: bool) -> None:
        self.setText("On" if checked else "Off")


class ListEditor(QWidget):
    """A simple editable string list with add and remove."""

    changed = Signal()

    def __init__(self, placeholder: str = "", hint: str = "", parent=None) -> None:
        super().__init__(parent)
        self._items: list[str] = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        self.list = QListWidget()
        self.list.setMinimumHeight(96)
        self.list.setMaximumHeight(130)
        layout.addWidget(self.list)
        row = QHBoxLayout()
        row.setSpacing(6)
        self.input = QLineEdit()
        self.input.setPlaceholderText(placeholder)
        self.input.returnPressed.connect(self._add)
        row.addWidget(self.input, 1)
        add_btn = QPushButton("Add")
        add_btn.clicked.connect(self._add)
        row.addWidget(add_btn)
        self.remove_btn = QPushButton("Remove")
        self.remove_btn.clicked.connect(self._remove)
        row.addWidget(self.remove_btn)
        layout.addLayout(row)
        if hint:
            lbl = QLabel(hint)
            lbl.setObjectName("hint")
            lbl.setWordWrap(True)
            layout.addWidget(lbl)

    def _add(self) -> None:
        value = " ".join(self.input.text().split()).strip()
        if not value:
            return
        for existing in self._items:
            if existing.lower() == value.lower():
                self.input.clear()
                return
        self._items.append(value)
        self.list.addItem(value)
        self.input.clear()
        self.changed.emit()

    def _remove(self) -> None:
        row = self.list.currentRow()
        if row < 0:
            return
        self.list.takeItem(row)
        del self._items[row]
        self.changed.emit()

    def values(self) -> list[str]:
        return list(self._items)

    def set_values(self, values: list[str]) -> None:
        self._items = [str(v) for v in values if str(v).strip()]
        self.list.clear()
        self.list.addItems(self._items)


class PageHeader(QWidget):
    def __init__(self, title: str, subtitle: str = "", parent=None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        lbl = QLabel(title)
        lbl.setObjectName("pageTitle")
        layout.addWidget(lbl)
        if subtitle:
            sub = QLabel(subtitle)
            sub.setObjectName("pageSubtitle")
            sub.setWordWrap(True)
            layout.addWidget(sub)


def form_row(label: str, widget: QWidget, hint: str = "") -> QWidget:
    """Vertical field: label, widget, optional hint."""
    box = QWidget()
    layout = QVBoxLayout(box)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(4)
    lbl = QLabel(label)
    lbl.setStyleSheet("font-weight: 600;")
    layout.addWidget(lbl)
    layout.addWidget(widget)
    if hint:
        hint_lbl = QLabel(hint)
        hint_lbl.setObjectName("hint")
        hint_lbl.setWordWrap(True)
        layout.addWidget(hint_lbl)
    return box


def hline() -> QFrame:
    line = QFrame()
    line.setFrameShape(QFrame.HLine)
    line.setStyleSheet("color: #EEF0F4; background: #EEF0F4; max-height: 1px; border: none;")
    line.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
    return line
