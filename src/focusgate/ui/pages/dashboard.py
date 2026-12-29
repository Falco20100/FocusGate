"""Dashboard: live status, study progress, reward timer, recent nudge log."""

from __future__ import annotations

import math
import time

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..dialogs import PauseDialog, ProofDialog, ask_passphrase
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
    "nudge_only": "Nudge only",
    "tab_block": "Tab blocked",
    "tab_closed": "Tab closed",
    "warning": "Warning",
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
        self._preset_sig: tuple | None = None
        self._streak_ts = 0.0
        self._streak_data: dict | None = None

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
        self.start_btn = QPushButton("Start studying")
        self.start_btn.setObjectName("primary")
        self.start_btn.clicked.connect(self._start_study)
        buttons.addWidget(self.start_btn)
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

        # ------------------------------------------------ quick task switch
        quick = QHBoxLayout()
        quick.setSpacing(8)
        quick_lbl = QLabel("Now studying:")
        quick_lbl.setStyleSheet("font-weight: 600; color: #374151;")
        quick.addWidget(quick_lbl)
        self.task_edit = QLineEdit()
        self.task_edit.setPlaceholderText("e.g. Calculus chapter 3 homework")
        quick.addWidget(self.task_edit, 1)
        self.task_btn = QPushButton("Set")
        self.task_btn.clicked.connect(self._set_task)
        quick.addWidget(self.task_btn)
        st_layout.addLayout(quick)

        preset_row = QHBoxLayout()
        preset_row.setSpacing(8)
        preset_lbl = QLabel("Study preset:")
        preset_lbl.setStyleSheet("font-weight: 600; color: #374151;")
        preset_row.addWidget(preset_lbl)
        self.preset_combo = QComboBox()
        preset_row.addWidget(self.preset_combo, 1)
        self.preset_btn = QPushButton("Use preset")
        self.preset_btn.clicked.connect(self._use_preset)
        preset_row.addWidget(self.preset_btn)
        st_layout.addLayout(preset_row)

        self.quick_msg = QLabel("")
        self.quick_msg.setObjectName("hint")
        self.quick_msg.setWordWrap(True)
        st_layout.addWidget(self.quick_msg)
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
        self.streak_label = QLabel("")
        self.streak_label.setStyleSheet("color: #374151; font-weight: 600;")
        self.streak_label.setWordWrap(True)
        pr.addWidget(self.streak_label)
        self.week_goal_label = QLabel("")
        self.week_goal_label.setObjectName("muted")
        self.week_goal_label.setWordWrap(True)
        pr.addWidget(self.week_goal_label)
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
        self.table.setMinimumHeight(150)
        log_card.body.addWidget(self.table)
        self.empty_label = QLabel("No nudges yet. Stay on task.")
        self.empty_label.setObjectName("hint")
        log_card.body.addWidget(self.empty_label)
        root.addWidget(log_card, 1)

        self.refresh(force_history=True)

    # ------------------------------------------------------------------ actions
    def _ask_passphrase(self, title: str) -> tuple[bool, str]:
        """Return (allowed_to_continue, passphrase)."""
        if not self.ctrl.lock_enabled():
            return True, ""
        typed = ask_passphrase(self, title)
        if typed is None:
            return False, ""
        return True, typed

    def _finish(self) -> None:
        snap = self.ctrl.snapshot()
        dlg = ProofDialog(self, goal_reached=bool(snap.get("goal_met_pending_confirm")))
        if dlg.exec():
            note, proof = dlg.result_data()
            proceed, passphrase = self._ask_passphrase("Break unlock is locked")
            if not proceed:
                self.refresh()
                return
            try:
                self.ctrl.confirm_finished(note, proof, passphrase=passphrase)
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
                proceed, passphrase = self._ask_passphrase("Pause is locked")
                if proceed:
                    try:
                        self.ctrl.pause(minutes, reason, passphrase=passphrase)
                    except ValueError as exc:
                        self.error_label.setText(str(exc))
                        self.error_label.show()
        self.refresh()

    def _lock_now(self) -> None:
        self.ctrl.lock_now()
        self.refresh()

    def _start_study(self) -> None:
        preset_id = self.preset_combo.currentData()
        ok, message = self.ctrl.start_study_session(int(preset_id) if preset_id is not None else None)
        self._show_quick(message, ok)
        self.refresh()

    def _set_task(self) -> None:
        ok, message = self.ctrl.set_task(self.task_edit.text())
        self._show_quick(message, ok)
        self.task_edit.clearFocus()
        self.refresh()

    def _use_preset(self) -> None:
        preset_id = self.preset_combo.currentData()
        if preset_id is None:
            self._show_quick("No presets yet. Save one on the Context & Habits page.", False)
            return
        ok, message = self.ctrl.apply_preset(int(preset_id))
        self._show_quick(message, ok)
        self.refresh()

    def _show_quick(self, text: str, ok: bool) -> None:
        self.quick_msg.setText(text)
        self.quick_msg.setStyleSheet("color: #166534; font-weight: 600;" if ok else "color: #B91C1C; font-weight: 600;")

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
        if not snap.get("within_schedule", True):
            self.next_check_label.setText(f"Outside study hours: checks resume at {self.ctrl.config.rules.schedule_start}.")
        elif pending:
            self.next_check_label.setText("Checks are paused until you confirm your work.")
        elif active and nxt is not None:
            self.next_check_label.setText(f"Next check in about {max(1, math.ceil(nxt))} s")
        elif active:
            self.next_check_label.setText("Next check starts in a moment...")
        else:
            self.next_check_label.setText("No checks right now.")

        app = snap.get("current_app") or ""
        title = snap.get("current_title") or ""
        site = snap.get("current_site") or ""
        site_txt = f"  [{site[:90]}]" if site else ""
        self.window_label.setText(f"Last active window: {app or '-'}" + (f" - {title}" if title else "") + site_txt)

        if not self.task_edit.hasFocus():
            task = self.ctrl.config.task_description or ""
            if self.task_edit.text() != task:
                self.task_edit.setText(task)
        self._refresh_presets()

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
        self._refresh_streaks(snap)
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

    def _refresh_streaks(self, snap: dict) -> None:
        now = time.time()
        if self._streak_data is None or now - self._streak_ts > 15.0:
            rules = self.ctrl.config.rules
            try:
                self._streak_data = self.ctrl.db.streaks(rules.goal_minutes, rules.weekly_goal_minutes)
            except Exception:
                self._streak_data = None
            self._streak_ts = now
        data = self._streak_data
        if not data:
            self.streak_label.setText("")
            self.week_goal_label.setText("")
            return
        current = data["current_streak"]
        day_word = "day" if current == 1 else "days"
        extra = ""
        if snap.get("exam_mode"):
            extra = "  Exam mode is on."
        self.streak_label.setText(f"Goal streak: {current} {day_word}  (best: {data['best_streak']}){extra}")
        goal_s = data.get("weekly_goal_seconds") or 0
        if goal_s > 0:
            self.week_goal_label.setText(
                f"This week: {fmt_duration(data['week_focus_seconds'])} of {int(goal_s // 60)} min weekly goal"
            )
        else:
            self.week_goal_label.setText("")

    def _refresh_presets(self) -> None:
        presets = self.ctrl.list_presets()
        sig = tuple((p["id"], p["name"]) for p in presets)
        if sig == self._preset_sig:
            return
        self._preset_sig = sig
        current = self.preset_combo.currentData()
        self.preset_combo.blockSignals(True)
        self.preset_combo.clear()
        for preset in presets:
            self.preset_combo.addItem(preset["name"], preset["id"])
        if current is not None:
            idx = self.preset_combo.findData(current)
            if idx >= 0:
                self.preset_combo.setCurrentIndex(idx)
        self.preset_combo.blockSignals(False)
        self.preset_combo.setEnabled(bool(presets))
        self.preset_btn.setEnabled(bool(presets))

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
