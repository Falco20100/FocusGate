"""Tests for reset to defaults and the wheel guard."""

from __future__ import annotations

import focusgate.app as app_module
from focusgate.core.db import DEFAULT_PROFILE, ContextDB
from focusgate.core.models import AppConfig, ProviderConfig, RulesConfig, SystemConfig
from focusgate.core.state import StudyState


def test_db_reset_all_clears_context_feedback_checks_presets(data_dir):
    db = ContextDB()
    db.save_profile({"focus": "Calculus exam", "nudge_tone": "Short and direct"})
    db.add_check(1000.0, "chrome.exe", "distraction", False, 0.9, "vision", secs=12.0)
    db.add_correction(1000.0, "chrome.exe", "on_task", "Course lecture")
    db.save_preset("Math", "Calculus", ["chrome.exe"], 45)
    db.reset_all()
    context = db.export_context()
    assert context["profile"] == DEFAULT_PROFILE
    assert context["corrections"] == []
    assert context["checks"] == []
    assert context["presets"] == []
    db.close()


def test_study_state_reset_clears_progress_and_timers(data_dir):
    state = StudyState()
    state.data.today_verified_seconds = 900.0
    state.data.today_nudges = 3
    state.data.goal_seconds = 300.0
    state.data.pause_until = 9999999999.0
    state.data.unlock_until = 9999999999.0
    state.reset()
    assert state.data.today_verified_seconds == 0.0
    assert state.data.today_nudges == 0
    assert state.data.goal_seconds == 0.0
    assert state.data.pause_until is None
    assert state.data.unlock_until is None
    assert StudyState().data.today_verified_seconds == 0.0  # saved to disk


def test_controller_reset_to_defaults(data_dir, monkeypatch):
    startup_calls: list[bool] = []
    monkeypatch.setattr(app_module, "set_start_with_windows", lambda enabled: startup_calls.append(bool(enabled)))
    monkeypatch.setattr(app_module.watchdog_mod, "spawn", lambda *a, **k: True)
    app_module.save_config(AppConfig(
        provider=ProviderConfig(model="my-custom-model"),
        rules=RulesConfig(blocked=["steam.exe"], blocked_sites=["reddit.com"]),
        system=SystemConfig(start_with_windows=True, browser_bridge_enabled=False),
        onboarding_done=True,
    ))
    ctrl = app_module.Controller()
    ctrl.bridge.start = lambda: None  # do not bind a port in the test
    try:
        ctrl.db.save_profile({"focus": "Calculus exam"})
        ctrl.db.add_correction(1000.0, "chrome.exe", "on_task", "Lecture")
        ctrl.db.save_preset("Math", "Calculus", ["chrome.exe"], 45)
        ctrl.history.add("nudge", app="chrome.exe", action="nudge")
        ctrl.state.data.today_verified_seconds = 600.0
        ctrl._engine._cooldowns["site:reddit.com"] = 9999999999.0
        ctrl._engine._strikes["site:reddit.com"] = [1000.0]

        ok, message = ctrl.reset_to_defaults()

        assert ok, message
        assert startup_calls == [False]
        defaults = AppConfig()
        assert ctrl.config.provider.model == defaults.provider.model
        assert ctrl.config.provider.preset == defaults.provider.preset
        assert ctrl.config.rules.blocked == []
        assert ctrl.config.rules.blocked_sites == []
        assert ctrl.config.system.start_with_windows is False
        assert ctrl.db.export_context()["profile"] == DEFAULT_PROFILE
        assert ctrl.db.export_context()["corrections"] == []
        assert ctrl.db.list_presets() == []
        assert ctrl.history.recent(10) == []
        assert ctrl.state.data.today_verified_seconds == 0.0
        assert ctrl._engine._cooldowns == {}
        assert ctrl._engine._strikes == {}
        loaded = app_module.load_config()
        assert loaded.provider.model == defaults.provider.model
        assert loaded.rules.blocked == []
    finally:
        ctrl.shutdown()


def test_controller_reset_requires_passphrase_when_locked(data_dir, monkeypatch):
    monkeypatch.setattr(app_module, "set_start_with_windows", lambda enabled: None)
    monkeypatch.setattr(app_module.watchdog_mod, "spawn", lambda *a, **k: True)
    app_module.save_config(AppConfig(
        rules=RulesConfig(blocked=["steam.exe"]),
        system=SystemConfig(browser_bridge_enabled=False),
        onboarding_done=True,
    ))
    ctrl = app_module.Controller()
    try:
        ok, _ = ctrl.set_lock("secret1")
        assert ok
        ok, message = ctrl.reset_to_defaults("wrong")
        assert not ok and "passphrase" in message.lower()
        assert ctrl.config.rules.blocked == ["steam.exe"]
        assert ctrl.lock_enabled()
        ok, _ = ctrl.reset_to_defaults("secret1")
        assert ok
        assert ctrl.lock_enabled() is False
        assert ctrl.config.rules.blocked == []
    finally:
        ctrl.shutdown()


def test_wheel_over_spinbox_scrolls_page_and_keeps_value(data_dir, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtWidgets import QApplication, QScrollArea, QSpinBox, QVBoxLayout, QWidget

    from focusgate.ui.widgets import WheelGuard

    app = QApplication.instance() or QApplication([])
    guard = WheelGuard(app)
    app.installEventFilter(guard)
    try:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.resize(300, 200)
        content = QWidget()
        layout = QVBoxLayout(content)
        spin = QSpinBox()
        spin.setRange(1, 100)
        spin.setValue(10)
        layout.addWidget(spin)
        filler = QWidget()
        filler.setMinimumHeight(800)
        layout.addWidget(filler)
        scroll.setWidget(content)
        scroll.show()
        app.processEvents()

        def wheel(target):
            pos = QPointF(target.width() / 2, target.height() / 2)
            event = QWheelEvent(
                pos, QPointF(target.mapToGlobal(pos.toPoint())), QPoint(0, 0), QPoint(0, -120),
                Qt.NoButton, Qt.NoModifier, Qt.ScrollUpdate, False,
            )
            QApplication.sendEvent(target, event)

        bar = scroll.verticalScrollBar()
        start = bar.value()
        wheel(spin)
        app.processEvents()
        assert spin.value() == 10  # value not changed by the wheel
        assert bar.value() > start  # page scrolled instead

        # Typing and arrow keys still change the value.
        spin.setFocus()
        spin.stepUp()
        assert spin.value() == 11
        scroll.close()
    finally:
        app.removeEventFilter(guard)
