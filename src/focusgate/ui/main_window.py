"""Main window: sidebar navigation, stacked pages, status and pause control."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QCloseEvent, QDesktopServices
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .dialogs import PauseDialog, ask_passphrase
from .icons import logo_pixmap
from .pages.context import ContextPage
from .pages.dashboard import DashboardPage
from .pages.privacy import PrivacyPage
from .pages.provider import ProviderPage
from .pages.review import ReviewPage
from .pages.rules import RulesPage
from .theme import QSS
from .widgets import StatusPill

NAV_ITEMS = [
    ("dashboard", "Dashboard"),
    ("provider", "AI Provider"),
    ("rules", "Rules && Intervals"),
    ("context", "Context && Habits"),
    ("review", "Review"),
    ("privacy", "Privacy && System"),
]


class MainWindow(QMainWindow):
    tick = Signal()
    hidden_to_tray = Signal()

    def __init__(self, ctrl) -> None:
        super().__init__()
        self.ctrl = ctrl
        self._really_quit = False
        self._pages: dict[str, QWidget] = {}
        self._nav_buttons: dict[str, QPushButton] = {}

        self.setWindowTitle("FocusGate")
        self.setMinimumSize(1020, 700)
        self.resize(1180, 780)
        self.setStyleSheet(QSS)

        root = QWidget()
        root.setObjectName("root")
        layout = QHBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.setCentralWidget(root)

        # ---------------------------------------------------------- sidebar
        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(236)
        side = QVBoxLayout(sidebar)
        side.setContentsMargins(16, 20, 16, 18)
        side.setSpacing(6)

        brand_row = QHBoxLayout()
        brand_row.setSpacing(10)
        logo = QLabel()
        logo.setPixmap(logo_pixmap(40))
        logo.setFixedSize(40, 40)
        brand_row.addWidget(logo)
        brand_text = QVBoxLayout()
        brand_text.setSpacing(0)
        brand = QLabel("FocusGate")
        brand.setObjectName("brand")
        brand_text.addWidget(brand)
        sub = QLabel("AI focus blocker")
        sub.setObjectName("brandSub")
        brand_text.addWidget(sub)
        brand_row.addLayout(brand_text)
        brand_row.addStretch(1)
        side.addLayout(brand_row)
        side.addSpacing(18)

        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        for key, label in NAV_ITEMS:
            btn = QPushButton(label)
            btn.setObjectName("nav")
            btn.setCheckable(True)
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda _=False, k=key: self.navigate(k))
            self._group.addButton(btn)
            self._nav_buttons[key] = btn
            side.addWidget(btn)

        side.addStretch(1)

        status_caption = QLabel("STATUS")
        status_caption.setStyleSheet("color: #9CA3AF; font-size: 11px; font-weight: 700; letter-spacing: 1px;")
        side.addWidget(status_caption)
        self.status_pill = StatusPill()
        side.addWidget(self.status_pill)
        self.side_next = QLabel("")
        self.side_next.setObjectName("hint")
        self.side_next.setWordWrap(True)
        side.addWidget(self.side_next)
        side.addSpacing(6)
        self.pause_btn = QPushButton("Pause...")
        self.pause_btn.clicked.connect(self._pause_clicked)
        side.addWidget(self.pause_btn)

        layout.addWidget(sidebar)

        # ---------------------------------------------------------- pages
        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(0)

        # Small update notice, shown only when a newer version exists.
        self._update_url = ""
        self._installer_url = ""
        self.update_banner = QFrame()
        self.update_banner.setObjectName("updateBanner")
        self.update_banner.setVisible(False)
        banner_row = QHBoxLayout(self.update_banner)
        banner_row.setContentsMargins(18, 8, 12, 8)
        banner_row.setSpacing(10)
        self.update_text = QLabel("")
        self.update_text.setObjectName("updateText")
        banner_row.addWidget(self.update_text, 1)
        self.update_now_btn = QPushButton("Update now")
        self.update_now_btn.setObjectName("primary")
        self.update_now_btn.clicked.connect(self._update_now)
        self.update_now_btn.setVisible(False)
        banner_row.addWidget(self.update_now_btn)
        self.update_open_btn = QPushButton("Open release page")
        self.update_open_btn.clicked.connect(self._open_update_url)
        banner_row.addWidget(self.update_open_btn)
        self.update_dismiss_btn = QPushButton("Dismiss")
        self.update_dismiss_btn.clicked.connect(self.update_banner.hide)
        banner_row.addWidget(self.update_dismiss_btn)
        right.addWidget(self.update_banner)

        self.stack = QStackedWidget()
        self._pages["dashboard"] = DashboardPage(ctrl)
        self._pages["provider"] = ProviderPage(ctrl)
        self._pages["rules"] = RulesPage(ctrl)
        self._pages["context"] = ContextPage(ctrl)
        self._pages["review"] = ReviewPage(ctrl)
        self._pages["privacy"] = PrivacyPage(ctrl)
        for key, _ in NAV_ITEMS:
            self.stack.addWidget(self._pages[key])
        right.addWidget(self.stack, 1)
        layout.addLayout(right, 1)

        self.navigate("dashboard")

        ctrl.update_available.connect(self.show_update_notice)
        ctrl.update_progress.connect(self.set_update_status)
        ctrl.update_failed.connect(self.set_update_error)

        self._timer = QTimer(self)
        self._timer.setInterval(500)
        self._timer.timeout.connect(self._on_timer)
        self._timer.start()
        self.refresh()

    # ------------------------------------------------------------------ navigation
    def navigate(self, key: str) -> None:
        if key not in self._pages:
            return
        page = self._pages[key]
        self.stack.setCurrentWidget(page)
        for k, btn in self._nav_buttons.items():
            btn.setChecked(k == key)
        if key in ("privacy", "context", "review"):
            page.refresh()

    def current_page_key(self) -> str:
        current = self.stack.currentWidget()
        for key, page in self._pages.items():
            if page is current:
                return key
        return "dashboard"

    def page(self, key: str) -> QWidget:
        return self._pages[key]

    # ------------------------------------------------------------------ update notice
    def show_update_notice(self, message: str, page_url: str = "", installer_url: str = "") -> None:
        """Show a small banner at the top of the window. It stays until dismissed."""
        self.update_text.setText(message)
        self._update_url = page_url or ""
        self._installer_url = installer_url or ""
        self.update_now_btn.setVisible(bool(self._installer_url))
        self.update_now_btn.setEnabled(True)
        self.update_open_btn.setVisible(bool(self._update_url))
        self.update_open_btn.setEnabled(True)
        self.update_dismiss_btn.setEnabled(True)
        self.update_banner.setVisible(True)

    def set_update_status(self, message: str) -> None:
        """Show download or install progress in the banner and lock its buttons."""
        self.update_text.setText(message)
        self.update_now_btn.setEnabled(False)
        self.update_open_btn.setEnabled(False)
        self.update_dismiss_btn.setEnabled(False)

    def set_update_error(self, message: str) -> None:
        self.update_text.setText(f"Update failed: {message}")
        self.update_now_btn.setEnabled(True)
        self.update_open_btn.setEnabled(True)
        self.update_dismiss_btn.setEnabled(True)

    def _update_now(self) -> None:
        passphrase = ""
        if self.ctrl.update_needs_passphrase():
            typed = ask_passphrase(self, "Update is locked")
            if typed is None:
                return
            passphrase = typed
        ok, message = self.ctrl.start_update(passphrase)
        if ok:
            self.set_update_status(message)
        else:
            self.update_text.setText(message)

    def _open_update_url(self) -> None:
        if self._update_url:
            QDesktopServices.openUrl(QUrl(self._update_url))

    # ------------------------------------------------------------------ button actions
    def _pause_clicked(self) -> None:
        snap = self.ctrl.snapshot()
        if snap["state"] == "paused":
            self.ctrl.resume()
        else:
            self._open_pause_dialog()
        self.refresh()

    def _open_pause_dialog(self, minutes: int = 15) -> None:
        dlg = PauseDialog(self, minutes=minutes)
        if dlg.exec():
            mins, reason = dlg.result_data()
            passphrase = ""
            if self.ctrl.lock_enabled():
                typed = ask_passphrase(self, "Pause is locked")
                if typed is None:
                    self.refresh()
                    return
                passphrase = typed
            try:
                self.ctrl.pause(mins, reason, passphrase=passphrase)
            except ValueError as exc:
                QMessageBox.warning(self, "Pause", str(exc))
        self.refresh()

    def pause_minutes(self, minutes: int) -> None:
        self._open_pause_dialog(minutes)

    # ------------------------------------------------------------------ refresh loop
    def _on_timer(self) -> None:
        self.refresh()
        self.tick.emit()

    def refresh(self) -> None:
        snap = self.ctrl.snapshot()
        self.status_pill.set_state(snap["state"], snap["label"])
        if snap["state"] == "paused":
            self.pause_btn.setText("Resume")
            self.side_next.setText(f"Paused, {int(snap['pause_remaining_s'])} s left")
        elif snap["state"] == "unlocked":
            self.pause_btn.setText("Pause...")
            self.pause_btn.setEnabled(False)
            self.side_next.setText(f"Break: {'goal' if snap.get('unlock_reason') == 'goal' else 'proof'}")
        else:
            self.pause_btn.setText("Pause...")
            self.pause_btn.setEnabled(True)
            nxt = snap.get("next_check_in_s")
            if snap.get("goal_met_pending_confirm"):
                self.side_next.setText("Goal reached: confirm your work")
            elif nxt is not None:
                self.side_next.setText(f"Next check in about {max(1, int(nxt + 0.5))} s")
            else:
                self.side_next.setText("Waiting for a check")
        page = self._pages.get(self.current_page_key())
        if page is not None and hasattr(page, "refresh"):
            page.refresh()

    def reload_settings_pages(self) -> None:
        self._pages["provider"].load_from_config()
        self._pages["rules"].load_from_config()
        self._pages["context"].load_form()
        self._pages["context"].refresh()
        self._pages["review"].refresh()
        self._pages["privacy"].reload_settings()

    # ------------------------------------------------------------------ close to tray
    def allow_close(self) -> None:
        self._really_quit = True

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        if self._really_quit:
            event.accept()
            return
        event.ignore()
        self.hide()
        self.hidden_to_tray.emit()

    def show_and_raise(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()
