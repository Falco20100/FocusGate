"""Context & Habits page: a study profile form, feedback, and learned habits."""

from __future__ import annotations

import time

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...core.db import DEFAULT_PROFILE, PROFILE_KEYS, TONES
from ..widgets import Card, PageHeader, form_row


class ContextPage(QWidget):
    def __init__(self, ctrl, parent=None) -> None:
        super().__init__(parent)
        self.ctrl = ctrl
        self.setObjectName("page")
        self._signature: tuple | None = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(28, 22, 28, 14)
        outer.setSpacing(12)
        outer.addWidget(PageHeader(
            "Context & Habits",
            "Tell FocusGate about your study in your own words, and correct it when it "
            "gets a verdict wrong. Everything is saved on this PC in a small database.",
        ))

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        content = QWidget()
        content.setObjectName("scrollContent")
        root = QVBoxLayout(content)
        root.setContentsMargins(0, 0, 8, 8)
        root.setSpacing(14)
        scroll.setWidget(content)
        outer.addWidget(scroll, 1)

        # ---------------------------------------------------------- profile form
        form_card = Card(
            "Study context form",
            "These notes go into the AI prompt with every check, so the model knows what "
            "counts as on-task for you. Keep them short and concrete.",
        )
        self.focus = QLineEdit()
        self.focus.setPlaceholderText("e.g. Calculus exam on Friday: chapters 3 and 4")
        form_card.body.addWidget(form_row("What are you working on right now?", self.focus))

        self.subjects = self._area("One per line, e.g.\nCalculus\nPhysics\nEnglish essay")
        form_card.body.addWidget(form_row("Subjects and courses", self.subjects))

        self.resources = self._area("One per line, e.g.\nKhan Academy\nonenote.exe\nLecture recordings for my course")
        form_card.body.addWidget(form_row("Study sites and apps that are on-task for me", self.resources))

        self.distractions = self._area("One per line, e.g.\nYouTube home feed\nTikTok\nSteam\nDiscord with friends")
        form_card.body.addWidget(form_row("Things that tempt me", self.distractions))

        self.notes = self._area(
            "e.g. I take notes in OneNote while watching lectures. YouTube is on-task only "
            "for my own course lectures. I check my phone when a task feels hard."
        )
        form_card.body.addWidget(form_row("My rules and notes for the AI", self.notes))

        self.tone = QComboBox()
        for tone in TONES:
            self.tone.addItem(tone)
        form_card.body.addWidget(form_row(
            "Tone of AI nudges", self.tone, "Used when FocusGate asks the AI to write a nudge message."
        ))

        save_row = QHBoxLayout()
        self.form_msg = QLabel("")
        self.form_msg.setWordWrap(True)
        save_row.addWidget(self.form_msg, 1)
        self.save_btn = QPushButton("Save context")
        self.save_btn.setObjectName("primary")
        self.save_btn.clicked.connect(self._save)
        save_row.addWidget(self.save_btn)
        form_card.body.addLayout(save_row)
        root.addWidget(form_card)

        # ---------------------------------------------------------- feedback form
        fb_card = Card(
            "Teach FocusGate",
            "Got a verdict wrong? Say what an app really means for you. One line of feedback "
            "becomes a learned rule for that app and goes into the AI context.",
        )
        fb_row = QHBoxLayout()
        fb_row.setSpacing(8)
        self.fb_app = QComboBox()
        self.fb_app.setEditable(True)
        self.fb_app.setInsertPolicy(QComboBox.NoInsert)
        self.fb_app.lineEdit().setPlaceholderText("app name, e.g. steam.exe")
        fb_row.addWidget(form_row("App", self.fb_app), 2)
        self.fb_verdict = QComboBox()
        self.fb_verdict.addItem("It is on-task for me", "on_task")
        self.fb_verdict.addItem("It is a distraction for me", "distraction")
        fb_row.addWidget(form_row("What is it really?", self.fb_verdict), 2)
        self.fb_note = QLineEdit()
        self.fb_note.setPlaceholderText("Optional note, e.g. Discord for the class group")
        fb_row.addWidget(form_row("Note", self.fb_note), 3)
        fb_btn = QPushButton("Save feedback")
        fb_btn.setObjectName("primary")
        fb_btn.clicked.connect(self._save_feedback)
        fb_wrap = QVBoxLayout()
        fb_wrap.addStretch(1)
        fb_wrap.addWidget(fb_btn)
        fb_row.addLayout(fb_wrap, 1)
        fb_card.body.addLayout(fb_row)

        self.fb_msg = QLabel("")
        self.fb_msg.setWordWrap(True)
        fb_card.body.addWidget(self.fb_msg)

        self.feedback_list = QListWidget()
        self.feedback_list.setMaximumHeight(118)
        fb_card.body.addWidget(self.feedback_list)
        fb_buttons = QHBoxLayout()
        del_btn = QPushButton("Delete selected feedback")
        del_btn.clicked.connect(self._delete_feedback)
        fb_buttons.addWidget(del_btn)
        fb_buttons.addStretch(1)
        fb_card.body.addLayout(fb_buttons)
        root.addWidget(fb_card)

        # ---------------------------------------------------------- learned habits
        habits_card = Card(
            "What FocusGate has learned",
            "Built from your last 5000 checks on this PC (app name and verdict only, never "
            "screenshots or titles). A short summary goes to the AI with each check.",
        )
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["App", "Checks", "On-task", "Distracted", "Last seen"])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setShowGrid(False)
        self.table.setFocusPolicy(Qt.NoFocus)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        for col in range(1, 5):
            header.setSectionResizeMode(col, QHeaderView.ResizeToContents)
        self.table.setMinimumHeight(160)
        habits_card.body.addWidget(self.table)
        self.empty_label = QLabel("No checks recorded yet. Habits appear after the first few checks.")
        self.empty_label.setObjectName("hint")
        habits_card.body.addWidget(self.empty_label)
        habits_buttons = QHBoxLayout()
        self.forget_app_btn = QPushButton("Forget selected app")
        self.forget_app_btn.clicked.connect(self._forget_app)
        habits_buttons.addWidget(self.forget_app_btn)
        forget_all_btn = QPushButton("Forget all habits and feedback")
        forget_all_btn.setObjectName("danger")
        forget_all_btn.clicked.connect(self._forget_all)
        habits_buttons.addWidget(forget_all_btn)
        habits_buttons.addStretch(1)
        habits_card.body.addLayout(habits_buttons)
        root.addWidget(habits_card)

        # ---------------------------------------------------------- study presets
        preset_card = Card(
            "Study presets",
            "Save your current task, allowed apps and study goal as a preset. Switch presets in one click from the "
            "dashboard or the tray menu, for example 'Math class' and 'English essay'.",
        )
        preset_row = QHBoxLayout()
        preset_row.setSpacing(8)
        self.preset_name = QLineEdit()
        self.preset_name.setPlaceholderText("Preset name, e.g. Math class")
        preset_row.addWidget(self.preset_name, 1)
        save_preset_btn = QPushButton("Save current task and rules as preset")
        save_preset_btn.setObjectName("primary")
        save_preset_btn.clicked.connect(self._save_preset)
        preset_row.addWidget(save_preset_btn)
        preset_card.body.addLayout(preset_row)
        self.preset_msg = QLabel("")
        self.preset_msg.setWordWrap(True)
        preset_card.body.addWidget(self.preset_msg)
        self.preset_list = QListWidget()
        self.preset_list.setMaximumHeight(118)
        preset_card.body.addWidget(self.preset_list)
        preset_buttons = QHBoxLayout()
        use_preset_btn = QPushButton("Use selected preset")
        use_preset_btn.clicked.connect(self._use_preset)
        preset_buttons.addWidget(use_preset_btn)
        del_preset_btn = QPushButton("Delete selected preset")
        del_preset_btn.clicked.connect(self._delete_preset)
        preset_buttons.addWidget(del_preset_btn)
        preset_buttons.addStretch(1)
        preset_card.body.addLayout(preset_buttons)
        root.addWidget(preset_card)
        root.addStretch(1)

        self.load_form()
        self.refresh()

    @staticmethod
    def _area(placeholder: str) -> QPlainTextEdit:
        edit = QPlainTextEdit()
        edit.setPlaceholderText(placeholder)
        edit.setFixedHeight(86)
        return edit

    # ------------------------------------------------------------------ form
    def load_form(self) -> None:
        profile = self.ctrl.db.get_profile()
        self.focus.setText(profile.get("focus", ""))
        self.subjects.setPlainText(profile.get("subjects", ""))
        self.resources.setPlainText(profile.get("resources", ""))
        self.distractions.setPlainText(profile.get("distractions", ""))
        self.notes.setPlainText(profile.get("notes", ""))
        idx = self.tone.findText(profile.get("nudge_tone", DEFAULT_PROFILE["nudge_tone"]))
        self.tone.setCurrentIndex(max(0, idx))

    def _save(self) -> None:
        profile = {
            "focus": self.focus.text().strip(),
            "subjects": self.subjects.toPlainText().strip(),
            "resources": self.resources.toPlainText().strip(),
            "distractions": self.distractions.toPlainText().strip(),
            "notes": self.notes.toPlainText().strip(),
            "nudge_tone": self.tone.currentText(),
        }
        if not any(profile[k] for k in PROFILE_KEYS if k != "nudge_tone"):
            self._show(self.form_msg, "The form is empty. Add at least one line so the AI has context.", False)
            return
        ok, message = self.ctrl.save_profile(profile)
        self._show(self.form_msg, message, ok)

    # ------------------------------------------------------------------ feedback
    def _save_feedback(self) -> None:
        app = self.fb_app.currentText().strip()
        verdict = self.fb_verdict.currentData()
        ok, message = self.ctrl.add_feedback(app, verdict, self.fb_note.text())
        self._show(self.fb_msg, message, ok)
        if ok:
            self.fb_note.clear()
            self.fb_app.setEditText("")
            self.refresh()

    def _selected_feedback_id(self) -> int | None:
        item = self.feedback_list.currentItem()
        if item is None:
            return None
        data = item.data(Qt.UserRole)
        return int(data) if data is not None else None

    def _delete_feedback(self) -> None:
        cid = self._selected_feedback_id()
        if cid is None:
            self._show(self.fb_msg, "Select a feedback line first.", False)
            return
        self.ctrl.delete_feedback(cid)
        self._show(self.fb_msg, "Feedback removed. FocusGate no longer uses that rule.", True)
        self.refresh()

    # ------------------------------------------------------------------ habits
    def _selected_app(self) -> str | None:
        row = self.table.currentRow()
        if row < 0:
            return None
        item = self.table.item(row, 0)
        return item.text() if item is not None else None

    def _forget_app(self) -> None:
        app = self._selected_app()
        if not app:
            self._show(self.fb_msg, "Select an app in the habits table first.", False)
            return
        self.ctrl.forget_app_history(app)
        self._show(self.fb_msg, f"Removed the history and feedback for {app}.", True)
        self.refresh()

    def _forget_all(self) -> None:
        self.ctrl.forget_learning()
        self._show(self.fb_msg, "All learned habits and feedback are deleted. Your context form is kept.", True)
        self.refresh()

    # ------------------------------------------------------------------ presets
    def _selected_preset_id(self) -> int | None:
        item = self.preset_list.currentItem()
        if item is None:
            return None
        data = item.data(Qt.UserRole)
        return int(data) if data is not None else None

    def _save_preset(self) -> None:
        cfg = self.ctrl.config
        ok, message = self.ctrl.save_preset(
            self.preset_name.text(), cfg.task_description, cfg.rules.allowed_apps, cfg.rules.goal_minutes
        )
        self._show(self.preset_msg, message, ok)
        if ok:
            self.preset_name.clear()
            self.refresh()

    def _use_preset(self) -> None:
        pid = self._selected_preset_id()
        if pid is None:
            self._show(self.preset_msg, "Select a preset in the list first.", False)
            return
        ok, message = self.ctrl.apply_preset(pid)
        self._show(self.preset_msg, message, ok)

    def _delete_preset(self) -> None:
        pid = self._selected_preset_id()
        if pid is None:
            self._show(self.preset_msg, "Select a preset in the list first.", False)
            return
        self.ctrl.delete_preset(pid)
        self._show(self.preset_msg, "Preset deleted.", True)
        self.refresh()

    @staticmethod
    def _show(label: QLabel, text: str, ok: bool) -> None:
        label.setText(text)
        label.setStyleSheet(
            "color: #166534; font-weight: 600;" if ok else "color: #B91C1C; font-weight: 600;"
        )

    # ------------------------------------------------------------------ view
    def refresh(self) -> None:
        habits = self.ctrl.db.habits(limit=12)
        corrections = self.ctrl.db.list_corrections(limit=30)
        presets = self.ctrl.list_presets()
        signature = (tuple((h["app"], h["checks"], h["on_task"], h["distracted"]) for h in habits),
                     tuple((c["id"], c["verdict"], c["note"]) for c in corrections),
                     tuple((p["id"], p["name"], p["task"], p["goal_minutes"]) for p in presets))
        if signature == self._signature:
            return
        self._signature = signature

        # presets list
        self.preset_list.clear()
        for p in presets:
            apps = ", ".join(p["allowed_apps"]) or "no extra allowed apps"
            item = QListWidgetItem(
                f"{p['name']}  ->  {p['task'] or '(same task)'}  |  goal {p['goal_minutes']} min  |  {apps}"
            )
            item.setData(Qt.UserRole, p["id"])
            self.preset_list.addItem(item)
        if not presets:
            self.preset_list.addItem(QListWidgetItem("No presets yet. Name one above and save it."))

        # feedback list
        self.feedback_list.clear()
        for c in corrections:
            label = "on-task" if c["verdict"] == "on_task" else "a distraction"
            when = time.strftime("%d %b %H:%M", time.localtime(c["ts"]))
            text = f"{c['app']}  ->  {label}   ({when})"
            if c["note"]:
                text += f"  -  {c['note']}"
            item = QListWidgetItem(text)
            item.setData(Qt.UserRole, c["id"])
            self.feedback_list.addItem(item)
        if not corrections:
            self.feedback_list.addItem(QListWidgetItem("No feedback yet. Use the form above to teach FocusGate."))

        # habits table
        self.table.setRowCount(len(habits))
        for row, h in enumerate(habits):
            values = [
                h["app"], str(h["checks"]), str(h["on_task"]), str(h["distracted"]),
                time.strftime("%d %b %H:%M", time.localtime(h["last_ts"])),
            ]
            for col, value in enumerate(values):
                item = QTableWidgetItem(value)
                if col > 0:
                    item.setTextAlignment(Qt.AlignCenter)
                self.table.setItem(row, col, item)
            self.table.setRowHeight(row, 30)
        self.empty_label.setVisible(not habits)

        # app suggestions for the feedback form
        current = self.fb_app.currentText()
        self.fb_app.blockSignals(True)
        self.fb_app.clear()
        self.fb_app.addItems([h["app"] for h in habits])
        self.fb_app.setEditText(current)
        self.fb_app.blockSignals(False)
