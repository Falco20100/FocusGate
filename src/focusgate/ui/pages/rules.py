"""Rules and intervals page."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ...core.models import DEFAULT_FALLBACK_KEYWORDS, RulesConfig
from ..widgets import Card, ListEditor, PageHeader, Toggle, form_row


class RulesPage(QWidget):
    def __init__(self, ctrl, parent=None) -> None:
        super().__init__(parent)
        self.ctrl = ctrl
        self.setObjectName("page")

        outer = QVBoxLayout(self)
        outer.setContentsMargins(28, 22, 28, 14)
        outer.setSpacing(12)
        outer.addWidget(PageHeader(
            "Rules & Intervals",
            "How often FocusGate looks, what counts as on-task, and what happens when you get distracted.",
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

        # ---------------------------------------------------------- intervals
        card = Card("Random check interval", "Each check waits a random time between the minimum and the maximum.")
        row = QHBoxLayout()
        row.setSpacing(14)
        self.min_s = QSpinBox()
        self.min_s.setRange(2, 300)
        self.min_s.setSuffix(" s")
        row.addWidget(form_row("Minimum interval", self.min_s), 1)
        self.max_s = QSpinBox()
        self.max_s.setRange(2, 300)
        self.max_s.setSuffix(" s")
        row.addWidget(form_row("Maximum interval", self.max_s), 1)
        row.addStretch(1)
        card.body.addLayout(row)
        root.addWidget(card)

        # ---------------------------------------------------------- lists
        lists_row = QHBoxLayout()
        lists_row.setSpacing(14)

        allowed_card = Card("Allowed apps", "Always on-task. No AI call is made for these.")
        self.allowed = ListEditor(
            placeholder="e.g. code.exe or onenote.exe",
            hint="Process names ending in .exe. Find the name in Task Manager, Details tab.",
        )
        allowed_card.body.addWidget(self.allowed)
        lists_row.addWidget(allowed_card, 1)

        blocked_card = Card("Blocked apps and title words", "Always a distraction. Closed or minimized at once.")
        self.blocked = ListEditor(
            placeholder="e.g. steam.exe, discord.exe, YouTube, TikTok",
            hint="A name ending in .exe matches the app. Any other text matches the window title.",
        )
        blocked_card.body.addWidget(self.blocked)
        lists_row.addWidget(blocked_card, 1)
        root.addLayout(lists_row)

        # ---------------------------------------------------------- action
        action_card = Card("When you get distracted")
        grid = QHBoxLayout()
        grid.setSpacing(14)
        self.action = QComboBox()
        self.action.addItem("Close the window (recommended)", "close")
        self.action.addItem("Minimize the window", "minimize")
        grid.addWidget(form_row("Action", self.action), 2)

        strict_box = QVBoxLayout()
        strict_lbl = QLabel("Strict mode")
        strict_lbl.setStyleSheet("font-weight: 600;")
        strict_box.addWidget(strict_lbl)
        self.strict = Toggle(False)
        strict_row = QHBoxLayout()
        strict_row.addWidget(self.strict)
        strict_row.addStretch(1)
        strict_box.addLayout(strict_row)
        strict_box.addStretch(1)
        grid.addLayout(strict_box, 1)
        action_card.body.addLayout(grid)
        strict_hint = QLabel(
            "Off: the app sends a normal close request. On: if the app is still open after 1.5 s, "
            "FocusGate ends the process. System windows are never touched."
        )
        strict_hint.setObjectName("hint")
        strict_hint.setWordWrap(True)
        action_card.body.addWidget(strict_hint)

        row2 = QHBoxLayout()
        row2.setSpacing(14)
        self.confidence = QDoubleSpinBox()
        self.confidence.setRange(0.0, 1.0)
        self.confidence.setSingleStep(0.05)
        self.confidence.setDecimals(2)
        row2.addWidget(form_row(
            "Minimum AI confidence to count time", self.confidence,
            "Below this value the check gives no study credit.",
        ), 1)
        self.cooldown = QSpinBox()
        self.cooldown.setRange(0, 600)
        self.cooldown.setSuffix(" s")
        row2.addWidget(form_row(
            "Nudge cooldown", self.cooldown,
            "Wait this long before acting on or nudging about the same app again.",
        ), 1)
        action_card.body.addLayout(row2)

        row2b = QHBoxLayout()
        row2b.setSpacing(14)
        self.close_warning = QSpinBox()
        self.close_warning.setRange(0, 60)
        self.close_warning.setSuffix(" s")
        row2b.addWidget(form_row(
            "Warning before closing", self.close_warning,
            "Show a banner with 'Close now' and 'That was on-task' for this many seconds. 0 = close at once.",
        ), 1)
        self.ai_cache = QSpinBox()
        self.ai_cache.setRange(0, 120)
        self.ai_cache.setSuffix(" min")
        row2b.addWidget(form_row(
            "Reuse an AI verdict", self.ai_cache,
            "For the same app and window title, reuse the last AI answer for this long. Saves time and API cost. 0 = always ask.",
        ), 1)
        action_card.body.addLayout(row2b)
        root.addWidget(action_card)

        # ---------------------------------------------------------- goal & reward
        goal_card = Card("Study goal and break")
        row3 = QHBoxLayout()
        row3.setSpacing(14)
        self.goal = QSpinBox()
        self.goal.setRange(5, 480)
        self.goal.setSuffix(" min")
        row3.addWidget(form_row("Study goal (verified on-task time)", self.goal), 1)
        self.reward = QSpinBox()
        self.reward.setRange(5, 120)
        self.reward.setSuffix(" min")
        row3.addWidget(form_row("Break (reward) duration", self.reward), 1)
        overlay_box = QVBoxLayout()
        ov_lbl = QLabel("On-screen nudge overlay")
        ov_lbl.setStyleSheet("font-weight: 600;")
        overlay_box.addWidget(ov_lbl)
        self.overlay = Toggle(True)
        ov_row = QHBoxLayout()
        ov_row.addWidget(self.overlay)
        ov_row.addStretch(1)
        overlay_box.addLayout(ov_row)
        overlay_box.addStretch(1)
        row3.addLayout(overlay_box, 1)
        goal_card.body.addLayout(row3)
        goal_hint = QLabel(
            "When verified time reaches the goal, checks stop and the dashboard asks you to confirm "
            "finished work. The break starts after you confirm, or earlier with proof."
        )
        goal_hint.setObjectName("hint")
        goal_hint.setWordWrap(True)
        goal_card.body.addWidget(goal_hint)
        root.addWidget(goal_card)

        # ---------------------------------------------------------- budgets & hours
        limit_card = Card(
            "Daily budgets and study hours",
            "A budget allows an app only for a few minutes per day. Study hours limit when FocusGate checks at all.",
        )
        budget_lbl = QLabel("Daily budgets: app=minutes per day")
        budget_lbl.setStyleSheet("font-weight: 600;")
        limit_card.body.addWidget(budget_lbl)
        self.budgets = ListEditor(
            placeholder="e.g. steam.exe=30 or chrome.exe=45",
            hint="App process name, equals sign, minutes per day. When the budget is used up, the app becomes a distraction until midnight. Applies to apps that would otherwise be on-task (allowed list, feedback, or AI).",
        )
        limit_card.body.addWidget(self.budgets)

        sched_row = QHBoxLayout()
        sched_row.setSpacing(14)
        sched_box = QVBoxLayout()
        sched_lbl = QLabel("Only check during study hours")
        sched_lbl.setStyleSheet("font-weight: 600;")
        sched_box.addWidget(sched_lbl)
        self.schedule_toggle = Toggle(False)
        tog_row = QHBoxLayout()
        tog_row.addWidget(self.schedule_toggle)
        tog_row.addStretch(1)
        sched_box.addLayout(tog_row)
        sched_box.addStretch(1)
        sched_row.addLayout(sched_box, 1)
        self.schedule_start = QLineEdit()
        self.schedule_start.setPlaceholderText("08:00")
        sched_row.addWidget(form_row("From (HH:MM)", self.schedule_start), 1)
        self.schedule_end = QLineEdit()
        self.schedule_end.setPlaceholderText("22:00")
        sched_row.addWidget(form_row("To (HH:MM)", self.schedule_end), 1)
        limit_card.body.addLayout(sched_row)
        sched_hint = QLabel(
            "Outside these hours FocusGate takes no checks. The dashboard shows when checks resume. "
            "Overnight ranges work too, for example 22:00 to 06:00."
        )
        sched_hint.setObjectName("hint")
        sched_hint.setWordWrap(True)
        limit_card.body.addWidget(sched_hint)
        root.addWidget(limit_card)

        row4 = QHBoxLayout()
        row4.setSpacing(14)
        self.adaptive = Toggle(True)
        row4.addWidget(form_row(
            "Adaptive check timing", self.adaptive,
            "Long clear on-task streak: check less often. Right after a nudge: check sooner. Exam mode: check faster.",
        ), 1)
        self.trust = Toggle(True)
        row4.addWidget(form_row(
            "Trust guard", self.trust,
            "If you often marked an app on-task, the AI must be very sure (0.90) before FocusGate closes it.",
        ), 1)
        limit_card.body.addLayout(row4)

        sched_row2 = QHBoxLayout()
        sched_row2.setSpacing(14)
        self.schedule_days = QLineEdit()
        self.schedule_days.setPlaceholderText("empty = every day, e.g. mon-fri")
        sched_row2.addWidget(form_row("Days", self.schedule_days), 1)
        self.schedule_blocks = QLineEdit()
        self.schedule_blocks.setPlaceholderText("empty = From-To above, e.g. 16:00-19:00, 20:30-22:00")
        sched_row2.addWidget(form_row("Study blocks", self.schedule_blocks), 2)
        limit_card.body.addLayout(sched_row2)
        sched_row3 = QHBoxLayout()
        sched_row3.setSpacing(14)
        self.exam_until = QLineEdit()
        self.exam_until.setPlaceholderText("YYYY-MM-DD, empty = off")
        sched_row3.addWidget(form_row(
            "Exam mode until", self.exam_until,
            "Until this date: strict close is used and checks run about 40% faster.",
        ), 1)
        self.weekly_goal = QSpinBox()
        self.weekly_goal.setRange(0, 3360)
        self.weekly_goal.setSingleStep(30)
        self.weekly_goal.setSuffix(" min")
        sched_row3.addWidget(form_row(
            "Weekly study goal", self.weekly_goal, "0 = off. Shown on the dashboard with your streak.",
        ), 1)
        limit_card.body.addLayout(sched_row3)
        root.addWidget(limit_card)

        # ---------------------------------------------------------- sites and friction
        site_card = Card(
            "Sites, privacy and friction",
            "Site rules use domains or URL parts, e.g. reddit.com or youtube.com/@course. "
            "Private apps and sites are never screenshotted and never sent to the AI.",
        )
        site_row = QHBoxLayout()
        site_row.setSpacing(14)
        block_col = QVBoxLayout()
        blk_lbl = QLabel("Blocked sites")
        blk_lbl.setStyleSheet("font-weight: 600;")
        block_col.addWidget(blk_lbl)
        self.blocked_sites = ListEditor(
            placeholder="e.g. reddit.com, tiktok.com, youtube.com/shorts",
            hint="A bare domain matches it and its subdomains. A part with / or ? matches any URL that contains it.",
        )
        block_col.addWidget(self.blocked_sites)
        site_row.addLayout(block_col, 1)
        allow_col = QVBoxLayout()
        all_lbl = QLabel("Allowed sites")
        all_lbl.setStyleSheet("font-weight: 600;")
        allow_col.addWidget(all_lbl)
        self.allowed_sites = ListEditor(
            placeholder="e.g. youtube.com/@mycourse, wikipedia.org",
            hint="Always on-task, even when a blocked word appears in the page title or address.",
        )
        allow_col.addWidget(self.allowed_sites)
        site_row.addLayout(allow_col, 1)
        site_card.body.addLayout(site_row)

        priv_row = QHBoxLayout()
        priv_row.setSpacing(14)
        pa_col = QVBoxLayout()
        pa_lbl = QLabel("Private apps (no screenshot, no AI)")
        pa_lbl.setStyleSheet("font-weight: 600;")
        pa_col.addWidget(pa_lbl)
        self.private_apps = ListEditor(placeholder="e.g. bank.exe, keepass.exe", hint="Process names ending in .exe.")
        pa_col.addWidget(self.private_apps)
        priv_row.addLayout(pa_col, 1)
        ps_col = QVBoxLayout()
        ps_lbl = QLabel("Private sites (no screenshot, no AI)")
        ps_lbl.setStyleSheet("font-weight: 600;")
        ps_col.addWidget(ps_lbl)
        self.private_sites = ListEditor(placeholder="e.g. mybank.com, web.whatsapp.com", hint="Domains or URL parts.")
        ps_col.addWidget(self.private_sites)
        priv_row.addLayout(ps_col, 1)
        site_card.body.addLayout(priv_row)

        fric_row = QHBoxLayout()
        fric_row.setSpacing(14)
        self.friction = Toggle(False)
        fric_row.addWidget(form_row(
            "Friction ladder", self.friction,
            "Off: same reaction every time. On: 1st distraction = nudge only, 2nd = close, 3rd = cooling-off block.",
        ), 1)
        self.friction_nudge_first = Toggle(True)
        fric_row.addWidget(form_row(
            "First strike is a nudge only", self.friction_nudge_first,
            "No window is closed on the first distraction in the time window.",
        ), 1)
        site_card.body.addLayout(fric_row)
        fric_row2 = QHBoxLayout()
        fric_row2.setSpacing(14)
        self.friction_strikes = QSpinBox()
        self.friction_strikes.setRange(2, 10)
        fric_row2.addWidget(form_row("Strike for cooling-off", self.friction_strikes), 1)
        self.friction_cooldown = QSpinBox()
        self.friction_cooldown.setRange(1, 120)
        self.friction_cooldown.setSuffix(" min")
        fric_row2.addWidget(form_row("Cooling-off block", self.friction_cooldown), 1)
        self.friction_window = QSpinBox()
        self.friction_window.setRange(5, 480)
        self.friction_window.setSuffix(" min")
        fric_row2.addWidget(form_row("Strike memory", self.friction_window), 1)
        site_card.body.addLayout(fric_row2)
        root.addWidget(site_card)

        # ---------------------------------------------------------- task and nudges
        nudge_card = Card("Task and nudge messages")
        self.task = QLineEdit()
        nudge_card.body.addWidget(form_row(
            "What are you working on?", self.task,
            "This sentence is sent to the AI with each check, e.g. 'Studying calculus, chapter 3 homework'.",
        ))
        self.nudges = ListEditor(
            placeholder="Add your own nudge message",
            hint="If you add messages here, FocusGate shows one of them at random instead of asking the AI to write one.",
        )
        nudge_lbl = QLabel("Custom nudge messages")
        nudge_lbl.setStyleSheet("font-weight: 600;")
        nudge_card.body.addWidget(nudge_lbl)
        nudge_card.body.addWidget(self.nudges)
        lang_row = QHBoxLayout()
        self.nudge_language = QComboBox()
        for lang in ("English", "Italiano", "Español", "Français", "Deutsch"):
            self.nudge_language.addItem(lang)
        lang_row.addWidget(form_row(
            "Nudge language", self.nudge_language,
            "The AI writes nudges in this language. The interface labels stay in English.",
        ), 1)
        lang_row.addStretch(1)
        nudge_card.body.addLayout(lang_row)
        root.addWidget(nudge_card)
        root.addStretch(1)

        # ---------------------------------------------------------- footer
        footer = QHBoxLayout()
        self.message = QLabel("")
        self.message.setWordWrap(True)
        footer.addWidget(self.message, 1)
        reset_btn = QPushButton("Reset to defaults")
        reset_btn.clicked.connect(self._reset_defaults)
        footer.addWidget(reset_btn)
        self.save_btn = QPushButton("Save rules")
        self.save_btn.setObjectName("primary")
        self.save_btn.clicked.connect(self._save)
        footer.addWidget(self.save_btn)
        outer.addLayout(footer)

        self.load_from_config()

    # ------------------------------------------------------------------ load / collect
    def load_from_config(self) -> None:
        r = self.ctrl.config.rules
        self._load_rules(r)
        self.task.setText(self.ctrl.config.task_description)

    def _load_rules(self, r: RulesConfig) -> None:
        self.min_s.setValue(r.interval_min_s)
        self.max_s.setValue(r.interval_max_s)
        self.allowed.set_values(r.allowed_apps)
        self.blocked.set_values(r.blocked)
        self.action.setCurrentIndex(max(0, self.action.findData(r.action)))
        self.strict.setChecked(r.strict_mode)
        self.confidence.setValue(r.confidence_threshold)
        self.cooldown.setValue(r.nudge_cooldown_s)
        self.close_warning.setValue(r.close_warning_s)
        self.ai_cache.setValue(r.ai_cache_minutes)
        self.goal.setValue(r.goal_minutes)
        self.reward.setValue(r.reward_minutes)
        self.overlay.setChecked(r.show_overlay)
        self.nudges.set_values(r.custom_nudges)
        self.budgets.set_values(r.budgets)
        self.schedule_toggle.setChecked(r.schedule_enabled)
        self.schedule_start.setText(r.schedule_start)
        self.schedule_end.setText(r.schedule_end)
        self.schedule_days.setText(r.schedule_days)
        self.schedule_blocks.setText(r.schedule_blocks)
        self.exam_until.setText(r.exam_mode_until)
        self.weekly_goal.setValue(r.weekly_goal_minutes)
        self.adaptive.setChecked(r.adaptive_timing)
        self.trust.setChecked(r.trust_enabled)
        self.blocked_sites.set_values(r.blocked_sites)
        self.allowed_sites.set_values(r.allowed_sites)
        self.private_apps.set_values(r.private_apps)
        self.private_sites.set_values(r.private_sites)
        self.friction.setChecked(r.friction_enabled)
        self.friction_nudge_first.setChecked(r.friction_nudge_first)
        self.friction_strikes.setValue(r.friction_strikes)
        self.friction_cooldown.setValue(r.friction_cooldown_min)
        self.friction_window.setValue(r.friction_window_min)
        if self.nudge_language.findText(r.nudge_language) < 0:
            self.nudge_language.addItem(r.nudge_language)
        self.nudge_language.setCurrentText(r.nudge_language)

    def _reset_defaults(self) -> None:
        self._load_rules(RulesConfig())
        self._show("Defaults loaded. Press Save rules to apply them.", ok=None)

    def _collect(self) -> tuple[RulesConfig | None, str]:
        try:
            rules = RulesConfig(
                interval_min_s=int(self.min_s.value()),
                interval_max_s=int(self.max_s.value()),
                allowed_apps=self.allowed.values(),
                blocked=self.blocked.values(),
                action=self.action.currentData(),
                strict_mode=bool(self.strict.isChecked()),
                goal_minutes=int(self.goal.value()),
                reward_minutes=int(self.reward.value()),
                confidence_threshold=float(self.confidence.value()),
                nudge_cooldown_s=int(self.cooldown.value()),
                close_warning_s=int(self.close_warning.value()),
                ai_cache_minutes=int(self.ai_cache.value()),
                custom_nudges=self.nudges.values(),
                show_overlay=bool(self.overlay.isChecked()),
                fallback_keywords=list(DEFAULT_FALLBACK_KEYWORDS),
                budgets=self.budgets.values(),
                schedule_enabled=bool(self.schedule_toggle.isChecked()),
                schedule_start=self.schedule_start.text().strip() or "08:00",
                schedule_end=self.schedule_end.text().strip() or "22:00",
                schedule_days=self.schedule_days.text().strip(),
                schedule_blocks=self.schedule_blocks.text().strip(),
                exam_mode_until=self.exam_until.text().strip(),
                weekly_goal_minutes=int(self.weekly_goal.value()),
                adaptive_timing=bool(self.adaptive.isChecked()),
                trust_enabled=bool(self.trust.isChecked()),
                blocked_sites=self.blocked_sites.values(),
                allowed_sites=self.allowed_sites.values(),
                private_apps=self.private_apps.values(),
                private_sites=self.private_sites.values(),
                friction_enabled=bool(self.friction.isChecked()),
                friction_nudge_first=bool(self.friction_nudge_first.isChecked()),
                friction_strikes=int(self.friction_strikes.value()),
                friction_cooldown_min=int(self.friction_cooldown.value()),
                friction_window_min=int(self.friction_window.value()),
                nudge_language=self.nudge_language.currentText(),
            )
        except Exception as exc:
            self._show(self._clean_error(exc), ok=False)
            return None, ""
        return rules, self.task.text().strip()

    @staticmethod
    def _clean_error(exc: Exception) -> str:
        text = str(exc)
        lines = [ln.strip() for ln in text.splitlines() if "Value error" in ln or "validation error" in ln.lower()]
        if lines:
            return " ".join(lines).replace("Value error, ", "")[:400]
        return text[:400]

    def _save(self) -> None:
        rules, task = self._collect()
        if rules is None:
            return
        ok, message = self.ctrl.save_rules(rules, task or "Studying / doing homework")
        self._show(message, ok=ok)

    def _show(self, text: str, ok: bool | None) -> None:
        self.message.setText(text)
        if ok is True:
            self.message.setStyleSheet("color: #166534; font-weight: 600;")
        elif ok is False:
            self.message.setStyleSheet("color: #B91C1C; font-weight: 600;")
        else:
            self.message.setStyleSheet("color: #6B7280;")

    def refresh(self) -> None:
        pass
