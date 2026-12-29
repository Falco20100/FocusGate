"""Review page: daily focus time, on-task share, best hours and top distractions."""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..theme import ACCENT, fmt_duration
from ..widgets import Card, PageHeader


class _FocusBars(QWidget):
    """Seven bars: one per day, height = on-task focus time."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._days: list[dict] = []
        self.setMinimumHeight(180)

    def set_days(self, days: list[dict]) -> None:
        self._days = list(days)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        width, height = self.width(), self.height()
        painter.fillRect(self.rect(), QColor("#FFFFFF"))
        if not self._days:
            painter.setPen(QColor("#9CA3AF"))
            painter.drawText(self.rect(), Qt.AlignCenter, "No checks in the last 7 days yet.")
            painter.end()
            return
        left, right, top, bottom = 12, 12, 24, 38
        chart_w = max(1, width - left - right)
        chart_h = max(1, height - top - bottom)
        peak = max([d["focus_seconds"] for d in self._days] + [1.0])
        font = QFont(self.font())
        font.setPointSize(9)
        painter.setFont(font)
        count = len(self._days)
        slot = chart_w / count
        bar_w = min(46.0, slot * 0.55)
        # baseline
        painter.setPen(QColor("#E5E7EB"))
        painter.drawLine(left, top + chart_h, width - right, top + chart_h)
        today = self._days[-1]["date"] if self._days else None
        for i, day in enumerate(self._days):
            cx = left + slot * i + slot / 2
            bar_h = chart_h * (day["focus_seconds"] / peak) if peak > 0 else 0.0
            bar_h = max(bar_h, 3.0) if day["focus_seconds"] > 0 else 0.0
            rect = QRectF(cx - bar_w / 2, top + chart_h - bar_h, bar_w, bar_h)
            color = ACCENT if day["date"] != today else "#16A34A"
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(color if bar_h > 0 else "#EEF0F6"))
            if bar_h > 0:
                painter.drawRoundedRect(rect, 5, 5)
            else:
                painter.drawRoundedRect(QRectF(cx - bar_w / 2, top + chart_h - 3, bar_w, 3), 1.5, 1.5)
            painter.setPen(QColor("#374151"))
            minutes = int(round(day["focus_seconds"] / 60.0))
            painter.drawText(QRectF(cx - slot / 2, top + chart_h - bar_h - 20, slot, 18), Qt.AlignCenter, f"{minutes} min")
            painter.setPen(QColor("#6B7280"))
            painter.drawText(QRectF(cx - slot / 2, top + chart_h + 6, slot, 16), Qt.AlignCenter, day["weekday"])
            score = day.get("score")
            painter.setPen(QColor("#9CA3AF"))
            painter.drawText(QRectF(cx - slot / 2, top + chart_h + 20, slot, 16), Qt.AlignCenter, f"{score}%" if score is not None else "-")
        painter.end()


class ReviewPage(QWidget):
    def __init__(self, ctrl, parent=None) -> None:
        super().__init__(parent)
        self.ctrl = ctrl
        self.setObjectName("page")
        self._signature: tuple | None = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(28, 22, 28, 14)
        outer.setSpacing(12)
        outer.addWidget(PageHeader(
            "Review",
            "Your last 7 days, built from local check counts and on-task time. No titles and no screenshots are stored.",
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

        # ---------------------------------------------------------- stat cards
        stats = QHBoxLayout()
        stats.setSpacing(14)
        self.today_card = self._stat_card(stats, "FOCUS TODAY")
        self.week_card = self._stat_card(stats, "FOCUS THIS WEEK")
        self.share_card = self._stat_card(stats, "ON-TASK SHARE (7 DAYS)")
        root.addLayout(stats)

        # ---------------------------------------------------------- chart
        chart_card = Card("Focus time per day", "Minutes of on-task time. The green bar is today. The small number below is the on-task share of that day.")
        self.bars = _FocusBars()
        chart_card.body.addWidget(self.bars)
        root.addWidget(chart_card)

        # ---------------------------------------------------------- AI trust
        trust_card = Card(
            "AI trust",
            "How often you corrected FocusGate with 'That was on-task' compared with distraction verdicts in the last 30 days. "
            "When an app gets many overrides, the trust guard asks the AI to be very sure (0.90) before closing it.",
        )
        trust_row = QHBoxLayout()
        self.trust_label = QLabel("")
        self.trust_label.setWordWrap(True)
        self.trust_label.setStyleSheet("font-weight: 600; color: #374151;")
        trust_row.addWidget(self.trust_label, 1)
        export_btn = QPushButton("Export checks as CSV...")
        export_btn.clicked.connect(self._export_csv)
        trust_row.addWidget(export_btn)
        trust_card.body.addLayout(trust_row)
        self.trust_table = self._table(["App", "Distraction verdicts", "On-task overrides", "Override rate"])
        trust_card.body.addWidget(self.trust_table)
        self.trust_empty = QLabel("No on-task overrides yet. Use 'That was on-task' to correct FocusGate and train the trust guard.")
        self.trust_empty.setObjectName("hint")
        trust_card.body.addWidget(self.trust_empty)
        root.addWidget(trust_card)

        # ---------------------------------------------------------- tables
        tables = QHBoxLayout()
        tables.setSpacing(14)

        dist_card = Card("Top distractions", "Apps that got the most distraction verdicts in the last 7 days.")
        self.dist_table = self._table(["App", "Distracted checks"])
        dist_card.body.addWidget(self.dist_table)
        self.dist_empty = QLabel("No distraction verdicts this week. Good work.")
        self.dist_empty.setObjectName("hint")
        dist_card.body.addWidget(self.dist_empty)
        tables.addWidget(dist_card, 1)

        hours_card = Card("Best focus hours", "Hours with the most on-task checks in the last 7 days.")
        self.hours_table = self._table(["Hour", "On-task", "Distracted"])
        hours_card.body.addWidget(self.hours_table)
        self.hours_empty = QLabel("Focus hours appear after a few on-task checks.")
        self.hours_empty.setObjectName("hint")
        hours_card.body.addWidget(self.hours_empty)
        tables.addWidget(hours_card, 1)
        root.addLayout(tables)
        root.addStretch(1)

        self.refresh()

    def _stat_card(self, row: QHBoxLayout, caption: str) -> QLabel:
        card = Card()
        cap = QLabel(caption)
        cap.setStyleSheet("color: #6B7280; font-size: 11px; font-weight: 700; letter-spacing: 1px;")
        card.body.addWidget(cap)
        value = QLabel("-")
        value.setStyleSheet("font-size: 26px; font-weight: 800; color: #111827;")
        card.body.addWidget(value)
        sub = QLabel("")
        sub.setObjectName("muted")
        sub.setWordWrap(True)
        card.body.addWidget(sub)
        card._sub = sub  # type: ignore[attr-defined]
        row.addWidget(card, 1)
        return value

    @staticmethod
    def _table(headers: list[str]) -> QTableWidget:
        table = QTableWidget(0, len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.verticalHeader().setVisible(False)
        table.setEditTriggers(QTableWidget.NoEditTriggers)
        table.setSelectionMode(QTableWidget.NoSelection)
        table.setShowGrid(False)
        table.setFocusPolicy(Qt.NoFocus)
        header = table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        for col in range(1, len(headers)):
            header.setSectionResizeMode(col, QHeaderView.ResizeToContents)
        table.setMinimumHeight(150)
        return table

    def _export_csv(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Export checks as CSV", "focusgate-checks.csv", "CSV files (*.csv)")
        if not path:
            return
        try:
            count = self.ctrl.db.export_checks_csv(path)
            self.trust_label.setText(f"Exported {count} checks to {path}")
        except Exception as exc:
            self.trust_label.setText(f"Export failed: {exc}")

    def refresh(self) -> None:
        try:
            data = self.ctrl.db.review(days=7)
            trust = self.ctrl.db.trust_stats(days=30)
        except Exception:
            return
        signature = (
            trust["checks"], trust["overrides"], trust["distracted"],
            tuple((a["app"], a["distracted"], a["overrides"]) for a in trust["apps"]),
            data["today_focus_seconds"], data["week_focus_seconds"], data["week_checks"],
            tuple((d["date"], d["focus_seconds"], d["checks"], d["score"]) for d in data["days"]),
            tuple((d["app"], d["count"]) for d in data["top_distractions"]),
        )
        if signature == self._signature:
            return
        self._signature = signature

        self.today_card.setText(fmt_duration(data["today_focus_seconds"]))
        self.today_card.parentWidget()._sub.setText("verified on-task time since midnight")
        self.week_card.setText(fmt_duration(data["week_focus_seconds"]))
        self.week_card.parentWidget()._sub.setText(f"{data['week_checks']} checks in 7 days")
        share = data.get("on_task_share")
        self.share_card.setText(f"{share}%" if share is not None else "-")
        best = data.get("best_hour")
        self.share_card.parentWidget()._sub.setText(
            f"best hour: {best:02d}:00" if best is not None else "no checks yet"
        )

        self.bars.set_days(data["days"])

        rate = trust.get("override_rate")
        if rate is None:
            self.trust_label.setText(
                f"{trust['overrides']} on-task overrides and {trust['distracted']} distraction verdicts in 30 days. Not enough data for a rate yet."
            )
        else:
            self.trust_label.setText(
                f"{trust['overrides']} on-task overrides, {trust['distracted']} distraction verdicts, "
                f"{trust['distraction_feedback']} distraction corrections in 30 days. "
                f"Override rate: {rate}% of disputed and distracting checks."
            )
        trust_apps = trust["apps"]
        self.trust_table.setRowCount(len(trust_apps))
        for row, item in enumerate(trust_apps):
            self.trust_table.setItem(row, 0, QTableWidgetItem(item["app"]))
            for col, value in ((1, item["distracted"]), (2, item["overrides"]), (3, f"{item['rate']}%")):
                cell = QTableWidgetItem(str(value))
                cell.setTextAlignment(Qt.AlignCenter)
                self.trust_table.setItem(row, col, cell)
            self.trust_table.setRowHeight(row, 30)
        self.trust_empty.setVisible(not trust_apps)

        top = data["top_distractions"]
        self.dist_table.setRowCount(len(top))
        for row, item in enumerate(top):
            self.dist_table.setItem(row, 0, QTableWidgetItem(item["app"]))
            count_item = QTableWidgetItem(str(item["count"]))
            count_item.setTextAlignment(Qt.AlignCenter)
            self.dist_table.setItem(row, 1, count_item)
            self.dist_table.setRowHeight(row, 30)
        self.dist_empty.setVisible(not top)

        hours = [h for h in data["hours"] if h["on_task"] or h["distracted"]]
        hours.sort(key=lambda h: (-h["on_task"], h["distracted"], h["hour"]))
        hours = hours[:6]
        self.hours_table.setRowCount(len(hours))
        for row, item in enumerate(hours):
            self.hours_table.setItem(row, 0, QTableWidgetItem(f"{item['hour']:02d}:00 - {item['hour']:02d}:59"))
            for col, key in ((1, "on_task"), (2, "distracted")):
                cell = QTableWidgetItem(str(item[key]))
                cell.setTextAlignment(Qt.AlignCenter)
                self.hours_table.setItem(row, col, cell)
            self.hours_table.setRowHeight(row, 30)
        self.hours_empty.setVisible(not hours)
