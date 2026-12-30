"""Light theme colours and Qt style sheet."""

from __future__ import annotations

ACCENT = "#4F46E5"
ACCENT_DARK = "#4338CA"
ACCENT_SOFT = "#EEF2FF"
BG = "#F4F5FA"
CARD = "#FFFFFF"
BORDER = "#E5E7EB"
TEXT = "#111827"
MUTED = "#6B7280"
SUCCESS = "#16A34A"
SUCCESS_SOFT = "#DCFCE7"
WARN = "#D97706"
WARN_SOFT = "#FEF3C7"
DANGER = "#DC2626"
DANGER_SOFT = "#FEE2E2"
INFO_SOFT = "#E0F2FE"
INFO = "#0369A1"

STATE_COLORS = {
    "monitoring": ("#64748B", "#F1F5F9"),
    "studying": (SUCCESS, SUCCESS_SOFT),
    "unlocked": (ACCENT, ACCENT_SOFT),
    "paused": (WARN, WARN_SOFT),
}

QSS = f"""
* {{
    font-family: "Segoe UI", "Inter", Arial, sans-serif;
    font-size: 13px;
    color: {TEXT};
}}
QMainWindow, QDialog, QWidget#root {{
    background: {BG};
}}
QWidget#page {{
    background: {BG};
}}
QWidget#scrollContent {{
    background: transparent;
}}
QLabel#pageTitle {{
    font-size: 22px;
    font-weight: 700;
}}
QLabel#pageSubtitle, QLabel#muted {{
    color: {MUTED};
}}
QLabel#cardTitle {{
    font-size: 15px;
    font-weight: 700;
}}
QLabel#hint {{
    color: {MUTED};
    font-size: 12px;
}}
QLabel#error {{
    color: {DANGER};
}}
QLabel#okText {{
    color: {SUCCESS};
}}
QFrame#card {{
    background: {CARD};
    border: 1px solid {BORDER};
    border-radius: 14px;
}}
QFrame#updateBanner {{
    background: {ACCENT_SOFT};
    border-bottom: 1px solid #C7D2FE;
}}
QLabel#updateText {{
    color: {ACCENT_DARK};
    font-weight: 600;
}}
QFrame#sidebar {{
    background: #FFFFFF;
    border-right: 1px solid {BORDER};
}}
QLabel#brand {{
    font-size: 18px;
    font-weight: 800;
    color: {TEXT};
}}
QLabel#brandSub {{
    color: {MUTED};
    font-size: 11px;
}}
QPushButton {{
    background: #FFFFFF;
    border: 1px solid {BORDER};
    border-radius: 8px;
    padding: 7px 14px;
    font-weight: 600;
}}
QPushButton:hover {{
    background: #F9FAFB;
    border-color: #D1D5DB;
}}
QPushButton:pressed {{
    background: #F3F4F6;
}}
QPushButton:disabled {{
    color: #9CA3AF;
    background: #F9FAFB;
}}
QPushButton#primary {{
    background: {ACCENT};
    border: 1px solid {ACCENT};
    color: #FFFFFF;
}}
QPushButton#primary:hover {{
    background: {ACCENT_DARK};
    border-color: {ACCENT_DARK};
}}
QPushButton#primary:disabled {{
    background: #A5B4FC;
    border-color: #A5B4FC;
    color: #FFFFFF;
}}
QPushButton#danger {{
    color: {DANGER};
}}
QPushButton#nav {{
    text-align: left;
    border: none;
    border-radius: 10px;
    padding: 10px 14px;
    background: transparent;
    color: #374151;
    font-weight: 600;
    font-size: 14px;
}}
QPushButton#nav:hover {{
    background: #F3F4F6;
}}
QPushButton#nav:checked {{
    background: {ACCENT_SOFT};
    color: {ACCENT_DARK};
}}
QPushButton#toggle {{
    border-radius: 13px;
    padding: 2px 12px;
    min-width: 54px;
    max-width: 54px;
    min-height: 24px;
    max-height: 24px;
    background: #E5E7EB;
    border: 1px solid #D1D5DB;
    color: #4B5563;
    font-weight: 700;
    font-size: 12px;
}}
QPushButton#toggle:checked {{
    background: {ACCENT};
    border-color: {ACCENT};
    color: #FFFFFF;
}}
QPushButton#toggle:disabled {{
    background: {ACCENT};
    border-color: {ACCENT};
    color: #FFFFFF;
}}
QLineEdit, QPlainTextEdit, QSpinBox, QDoubleSpinBox, QComboBox {{
    background: #FFFFFF;
    border: 1px solid #D1D5DB;
    border-radius: 8px;
    padding: 6px 9px;
    selection-background-color: {ACCENT};
    selection-color: #FFFFFF;
}}
QLineEdit:focus, QPlainTextEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{
    border: 1px solid {ACCENT};
}}
QLineEdit:disabled, QComboBox:disabled {{
    background: #F3F4F6;
    color: {MUTED};
}}
QComboBox::drop-down {{
    border: none;
    width: 22px;
}}
QComboBox QAbstractItemView {{
    background: #FFFFFF;
    border: 1px solid {BORDER};
    selection-background-color: {ACCENT_SOFT};
    selection-color: {TEXT};
    outline: none;
}}
QListWidget {{
    background: #FAFAFC;
    border: 1px solid {BORDER};
    border-radius: 8px;
    padding: 4px;
}}
QListWidget::item {{
    padding: 4px 6px;
    border-radius: 6px;
}}
QListWidget::item:selected {{
    background: {ACCENT_SOFT};
    color: {ACCENT_DARK};
}}
QTableWidget {{
    background: #FFFFFF;
    border: none;
    gridline-color: transparent;
    outline: none;
}}
QTableWidget::item {{
    padding: 6px 6px;
    border-bottom: 1px solid #F3F4F6;
}}
QHeaderView::section {{
    background: #FFFFFF;
    border: none;
    border-bottom: 1px solid {BORDER};
    padding: 6px;
    color: {MUTED};
    font-weight: 700;
    font-size: 12px;
    text-align: left;
}}
QProgressBar {{
    background: #EEF0F6;
    border: none;
    border-radius: 8px;
    height: 16px;
    text-align: center;
    color: transparent;
}}
QProgressBar::chunk {{
    background: {ACCENT};
    border-radius: 8px;
}}
QScrollArea {{
    border: none;
    background: transparent;
}}
QScrollBar:vertical {{
    background: transparent;
    width: 10px;
    margin: 2px;
}}
QScrollBar::handle:vertical {{
    background: #CBD5E1;
    border-radius: 4px;
    min-height: 30px;
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}
QMenu {{
    background: #FFFFFF;
    border: 1px solid {BORDER};
    border-radius: 8px;
    padding: 4px;
}}
QMenu::item {{
    padding: 6px 22px 6px 12px;
    border-radius: 6px;
}}
QMenu::item:selected {{
    background: {ACCENT_SOFT};
    color: {ACCENT_DARK};
}}
QMenu::item:disabled {{
    color: {MUTED};
}}
QMenu::separator {{
    height: 1px;
    background: {BORDER};
    margin: 4px 8px;
}}
"""


def repolish(widget) -> None:
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    widget.update()


def fmt_mmss(seconds: float) -> str:
    seconds = max(0, int(round(seconds)))
    minutes, secs = divmod(seconds, 60)
    if minutes >= 60:
        hours, minutes = divmod(minutes, 60)
        return f"{hours}h {minutes:02d}m"
    return f"{minutes}:{secs:02d}"


def fmt_duration(seconds: float) -> str:
    seconds = max(0, int(round(seconds)))
    minutes, secs = divmod(seconds, 60)
    if minutes >= 60:
        hours, minutes = divmod(minutes, 60)
        return f"{hours}h {minutes}m"
    if minutes:
        return f"{minutes}m {secs:02d}s"
    return f"{secs}s"
