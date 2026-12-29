"""Dashboard: live status, study progress, reward timer, recent nudge log."""

from __future__ import annotations

import math
import time

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QProgressBar,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..dialogs import PauseDialog, ProofDialog
from ..theme import fmt_duration, fmt_mmss
from ..widgets import Card, PageHeader

ACTION_LABELS = {
    "closed": "Closed",
    "killed": "Closed (strict)",
    "minimized": "Minimized",
    "skipped": "Skipped",
    "failed": "Failed",
    "none": "None",
    "cooldown": "Cooldown",
}

STATE_DESCRIPTIONS = {
    "monitoring": "Waiting for your first on-task check. Keep doing your task.",
    "studying": "You are on task. Verified time is counting toward your goal.",
    "unlocked": "Break time. Monitoring is paused until the timer ends.",
    "paused": "Monitoring is paused. Paused time does not count.",
}


class DashboardPage(QWidget):
    def __init__(self, ctrl, parent=None) -> None:
        super().__init__(parent)
        self.ctrl = ctrl
        self.setObjectName("page")
        self._last_history_refresh = 0.0

        root = QVBoxLayout(self)
        root.setContentsMargins(28, 22, 28, 22)
        root.setSpacing(14)
        root.addWidget(PageHeader(
            "Dashboard",
            "FocusGate checks your screen at random intervals and keeps your study time honest.",
        ))

        top = QHBoxLayout()
        top.setSpacing(14)

        # ------------------------------------------------ status card
        self.status_card = Card()
        st_layout = self.status_card.body
        self.status_title = QLabel("Monitoring")
        self.status_title.setStyleSheet("font-size: 28px; font-weight: 800;")
        st_layout.addWidget(self.status_title)
        self.status_desc = QLabel("")
        self.status_desc.setObjectName("muted")
        self.status_desc.setWordWrap(True)
        st_layout.addWidget(self.status_desc)

        self.next_check_label = QLabel("")
        self.next_check_label.setStyleSheet("font-weight: 600; color: #374151;")
        st_layout.addWidget(self.next_check_label)

        self.window_label = QLabel("")
        self.window_label.setObjectName("muted")
        self.window_label.setWordWrap(True)
        st_layout.addWidget(self.window_label)

        self.error_label = QLabel("")
        self.error_label.setObjectName("error")
        self.error_label.setWordWrap(True)
        self.error_label.hide()
        st_layout.addWidget(self.error_label)

        st_layout.addStretch(1)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        self.finish_btn = QPushButton("I finished my task")
        self.finish_btn.setObjectName("primary")
        self.finish_btn.clicked.connect(self._finish)
        buttons.addWidget(self.finish_btn)
        self.lock_btn = QPushButton("Lock now")
        self.lock_btn.clicked.connect(self._lock_now)
        buttons.addWidget(self.lock_btn)
        self.pause_btn = QPushButton("Pause...")
        self.pause_btn.clicked.connect(self._pause)
        buttons.addWidget(self.pause_btn)
        buttons.addStretch(1)
        st_layout.addLayout(buttons)
        top.addWidget(self.status_card, 3)

        # ------------------------------------------------ progress card
        self.progress_card = Card()
        pr = self.progress_card.body
        cap = QLabel("STUDY GOAL")
        cap.setStyleSheet("color: #6B7280; font-size: 11px; font-weight: 700; letter-spacing: 1px;")
        pr.addWidget(cap)
        self.progress_big = QLabel("0:00")
        self.progress_big.setStyleSheet("font-size: 30px; font-weight: 800;")
        pr.addWidget(self.progress_big)
        self.progress_target = QLabel("")
        self.progress_target.setObjectName("muted")
        pr.addWidget(self.progress_target)
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setFixedHeight(14)
        pr.addWidget(self.progress_bar)
        self.progress_percent = QLabel("")
        self.progress_percent.setStyleSheet("font-weight: 600;")
        pr.addWidget(self.progress_percent)
        self.today_label = QLabel("")
        self.today_label.setObjectName("muted")
        pr.addWidget(self.today_label)
        self.reward_label = QLabel("")
        self.reward_label.setStyleSheet(
            "color: #4338CA; font-weight: 700; font-size: 14px;"
        )
        pr.addWidget(self.reward_label)
        pr.addStretch(1)
        top.addWidget(self.progress_card, 2)
        root.addLayout(top)

        # ------------------------------------------------ banner
        self.banner = QLabel("")
        self.banner.setWordWrap(True)
        self.banner.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.banner.hide()
        root.addWidget(self.banner)

        # ------------------------------------------------ nudge log
        log_card = Card("Recent AI nudges", "Newest first. Only metadata is kept: time, app, verdict, action, message.")
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Time", "App", "AI verdict", "Action", "Nudge"])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(False)
        self.table.setFocusPolicy(Qt.NoFocus)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.Stretch)
        self.table.setMinimumHeight(210)
        log_card.body.addWidget(self.table)
        self.empty_label = QLabel("No nudges yet. Stay on task.")
        self.empty_label.setObjectName("hint")
        log_card.body.addWidget(self.empty_label)
        root.addWidget(log_card, 1)

        self.refresh(force_history=True)

    # ------------------------------------------------------------------ actions
    def _finish(self) -> None:
        snap = self.ctrl.snapshot()
        dlg = ProofDialog(self, goal_reached=bool(snap.get("goal_met_pending_confirm")))
        if dlg.exec():
            note, proof = dlg.result_data()
            try:
                self.ctrl.confirm_finished(note, proof)
            except ValueError as exc:
                self.error_label.setText(str(exc))
                self.error_label.show()
        self.refresh()

    def _pause(self) -> None:
        if self.ctrl.snapshot()["state"] == "paused":
            self.ctrl.resume()
        else:
            dlg = PauseDialog(self)
            if dlg.exec():
                minutes, reason = dlg.result_data()
                try:
                    self.ctrl.pause(minutes, reason)
                except ValueError as exc:
                    self.error_label.setText(str(exc))
                    self.error_label.show()
        self.refresh()

    def _lock_now(self) -> None:
        self.ctrl.lock_now()
        self.refresh()

    # ------------------------------------------------------------------ view
    def _set_banner(self, text: str, fg: str, bg: str) -> None:
        if not text:
            self.banner.hide()
            return
        self.banner.setText(text)
        self.banner.setStyleSheet(
            f"background: {bg}; color: {fg}; border-radius: 10px; padding: 10px 14px; font-weight: 600;"
        )
        self.banner.show()

    def refresh(self, force_history: bool = False) -> None:
        snap = self.ctrl.snapshot()
        state = snap["state"]
        pending = bool(snap.get("goal_met_pending_confirm"))
        active = bool(snap.get("monitoring_active"))

        if pending:
            self.status_title.setText("Goal reached")
            self.status_title.setStyleSheet("font-size: 28px; font-weight: 800; color: #16A34A;")
            self.status_desc.setText("Confirm your finished task to start the break.")
        else:
            color = {
                "monitoring": "#111827", "studying": "#16A34A", "unlocked": "#4F46E5", "paused": "#D97706",
            }.get(state, "#111827")
            self.status_title.setText(snap["label"])
            self.status_title.setStyleSheet(f"font-size: 28px; font-weight: 800; color: {color};")
            self.status_desc.setText(STATE_DESCRIPTIONS.get(state, ""))

        nxt = snap.get("next_check_in_s")
        if pending:
            self.next_check_label.setText("Checks are paused until you confirm your work.")
        elif active and nxt is not None:
            self.next_check_label.setText(f"Next check in about {max(1, math.ceil(nxt))} s")
        elif active:
            self.next_check_label.setText("Next check starts in a moment...")
        else:
            self.next_check_label.setText("No checks right now.")

        app = snap.get("current_app") or ""
        title = snap.get("current_title") or ""
        self.window_label.setText(f"Last active window: {app or '-'}" + (f" - {title}" if title else ""))

        err = snap.get("last_error")
        if err:
            self.error_label.setText(f"AI problem: {err}\nThe app uses the blocked-title fallback until the provider works again.")
            self.error_label.show()
        else:
            self.error_label.hide()

        self.finish_btn.setVisible(state != "unlocked" or pending)
        self.finish_btn.setText("Claim my break" if pending else "I finished my task")
        self.lock_btn.setVisible(state == "unlocked")
        self.pause_btn.setVisible(state in ("monitoring", "studying"))
        self.pause_btn.setText("Pause...")

        # progress
        goal_seconds = snap["goal_seconds"]
        target = snap["goal_target_seconds"]
        pct = int(round(snap["progress"] * 100))
        self.progress_big.setText(fmt_duration(goal_seconds))
        self.progress_target.setText(f"of {int(round(target / 60))} minutes study goal")
        self.progress_bar.setValue(pct)
        self.progress_percent.setText(f"{pct}% complete")
        self.today_label.setText(f"Verified on-task time today: {fmt_duration(snap['today_verified_seconds'])}")
        if state == "unlocked":
            reason = "Goal reached" if snap.get("unlock_reason") == "goal" else "Proof accepted"
            self.reward_label.setText(f"{reason} - break ends in {fmt_mmss(snap['unlock_remaining_s'])}")
        else:
            self.reward_label.setText("")

        if pending:
            self._set_banner(
                "Study goal reached. Press 'Claim my break' to confirm the work and unlock your break.",
                "#166534", "#DCFCE7",
            )
        elif state == "unlocked":
            self._set_banner(
                f"Break unlocked ({'goal reached' if snap.get('unlock_reason') == 'goal' else 'proof accepted'}). "
                f"Monitoring resumes in {fmt_mmss(snap['unlock_remaining_s'])}. Use 'Lock now' to go back sooner.",
                "#3730A3", "#EEF2FF",
            )
        elif state == "paused":
            self._set_banner(
                f"Paused for {fmt_mmss(snap['pause_remaining_s'])}. Reason: {snap.get('pause_reason') or ''}",
                "#92400E", "#FEF3C7",
            )
        else:
            self._set_banner("", "", "")

        if force_history or time.time() - self._last_history_refresh > 2.0:
            self._refresh_history()
            self._last_history_refresh = time.time()

    def _refresh_history(self) -> None:
        entries = self.ctrl.history.recent(50, kind="nudge")
        self.table.setRowCount(len(entries))
        for row, entry in enumerate(entries):
            ts = time.strftime("%H:%M:%S", time.localtime(entry.get("ts", 0)))
            source = entry.get("source", "")
            verdict = entry.get("category", "distraction")
            if source:
                verdict = f"{verdict} ({source})"
            values = [
                ts,
                entry.get("app", "-"),
                verdict,
                ACTION_LABELS.get(entry.get("action", "none"), entry.get("action", "")),
                entry.get("nudge", ""),
            ]
            for col, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                if col == 0:
                    item.setForeground(Qt.gray)
                self.table.setItem(row, col, item)
            self.table.setRowHeight(row, 32)
        self.empty_label.setVisible(not entries)
