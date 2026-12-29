"""Core logic tests: config, rules, scheduler, state machine, history."""

from __future__ import annotations

import random

import pytest
from pydantic import ValidationError

from focusgate.core.config import export_config, import_config, load_config, save_config
from focusgate.core.history import History
from focusgate.core.models import AppConfig, ProviderConfig, RulesConfig
from focusgate.core.rules import classify_by_rules, match_exe, match_keyword
from focusgate.core.scheduler import credit_cap, next_delay
from focusgate.core.state import State, StudyState


# ---------------------------------------------------------------- config
def test_defaults_match_spec():
    cfg = AppConfig()
    assert cfg.rules.interval_min_s == 5
    assert cfg.rules.interval_max_s == 20
    assert cfg.rules.action == "close"
    assert cfg.rules.strict_mode is False
    assert cfg.rules.goal_minutes == 45
    assert cfg.rules.reward_minutes == 20
    assert cfg.provider.preset == "ollama"
    assert cfg.provider.input_mode == "auto"
    assert cfg.system.start_with_windows is False


def test_interval_validation():
    with pytest.raises(ValidationError):
        RulesConfig(interval_min_s=1)
    with pytest.raises(ValidationError):
        RulesConfig(interval_min_s=30, interval_max_s=10)
    with pytest.raises(ValidationError):
        RulesConfig(interval_max_s=301)
    assert RulesConfig(interval_min_s=10, interval_max_s=10).interval_max_s == 10


def test_goal_reward_and_lists_validation():
    with pytest.raises(ValidationError):
        RulesConfig(goal_minutes=1)
    with pytest.raises(ValidationError):
        RulesConfig(reward_minutes=500)
    with pytest.raises(ValidationError):
        ProviderConfig(preset="nope")
    rules = RulesConfig(blocked=[" steam.exe ", "steam.exe", "YouTube", "  "])
    assert rules.blocked == ["steam.exe", "YouTube"]


def test_config_roundtrip_and_export_has_no_key(data_dir):
    cfg = AppConfig(task_description="Calculus homework")
    cfg.provider.model = "qwen2.5vl:3b"
    save_config(cfg)
    loaded = load_config()
    assert loaded.task_description == "Calculus homework"
    assert loaded.provider.model == "qwen2.5vl:3b"
    exported = export_config(loaded)
    assert "api_key" not in str(exported).lower()
    assert import_config(exported).task_description == "Calculus homework"
    with pytest.raises(ValueError):
        import_config({"rules": {"interval_min_s": 1}})


def test_broken_config_falls_back_to_defaults(data_dir, tmp_path):
    (tmp_path / "config.json").write_text("{not json", encoding="utf-8")
    assert load_config().rules.interval_min_s == 5


# ---------------------------------------------------------------- rules
def test_rule_matching():
    assert match_exe(["Steam.exe"], "steam.exe") == "Steam.exe"
    assert match_exe(["YouTube"], "youtube.exe") is None
    assert match_keyword(["YouTube", "steam.exe"], "Cat videos - YouTube") == "YouTube"
    assert match_keyword(["steam.exe"], "Steam") is None


def test_rules_fast_paths():
    base = dict(allowed_apps=["onenote.exe"], blocked=["steam.exe", "YouTube"])
    assert classify_by_rules("onenote.exe", "Homework", **base)["on_task"] is True
    blocked = classify_by_rules("steam.exe", "Steam", **base)
    assert blocked["on_task"] is False and blocked["matched"] == "steam.exe"
    title = classify_by_rules("chrome.exe", "Funny cats - YouTube", **base)
    assert title["on_task"] is False and title["category"] == "distraction"
    assert classify_by_rules("chrome.exe", "Wikipedia", **base) is None
    assert classify_by_rules("explorer.exe", "Downloads", **base)["on_task"] is True
    assert classify_by_rules("focusgate.exe", "FocusGate", **base)["on_task"] is True
    assert classify_by_rules("focusgate.exe", "FocusGate", **base)["source"] == "rules"


def test_fallback_keywords_only_when_requested():
    args = dict(allowed_apps=[], blocked=[], fallback_keywords=["netflix"])
    assert classify_by_rules("chrome.exe", "Netflix", **args) is None
    verdict = classify_by_rules("chrome.exe", "Netflix", use_fallback_keywords=True, **args)
    assert verdict["on_task"] is False and verdict["source"] == "fallback"


# ---------------------------------------------------------------- scheduler
def test_random_delay_bounds_and_spread():
    rng = random.Random(7)
    values = [next_delay(5, 20, rng) for _ in range(500)]
    assert all(5 <= v <= 20 for v in values)
    assert max(values) - min(values) > 10
    assert next_delay(30, 10) >= 10
    assert credit_cap(5, 20) == 40


# ---------------------------------------------------------------- state machine
def make_state(rules: RulesConfig | None = None):
    rules = rules or RulesConfig(goal_minutes=5, reward_minutes=20, interval_min_s=5, interval_max_s=20)
    return StudyState(rules=lambda: rules, path=None, data=__import__("focusgate.core.state", fromlist=["PersistedState"]).PersistedState())


def test_state_file_is_written(data_dir):
    state = StudyState(rules=lambda: RulesConfig())
    state.record_check(100.0, on_task=True, confidence=0.9, category="study", evidence="x", source="vision", app="a.exe")
    assert (data_dir / "state.json").exists()
    again = StudyState(rules=lambda: RulesConfig())
    assert again.data.last_check_ts == 100.0


def test_credit_requires_on_task_confidence_and_sane_gap():
    state = make_state()
    # first check sets the anchor, gives no credit
    state.record_check(100.0, on_task=True, confidence=0.9, category="study", evidence="", source="vision", app="onenote.exe")
    assert state.data.goal_seconds == 0
    # second check 10 s later: on task, confident -> 10 s
    state.record_check(110.0, on_task=True, confidence=0.9, category="study", evidence="", source="vision", app="onenote.exe")
    assert state.data.goal_seconds == pytest.approx(10.0)
    assert state.state(110.0) == State.STUDYING
    # low confidence: no credit
    state.record_check(120.0, on_task=True, confidence=0.3, category="study", evidence="", source="vision", app="onenote.exe")
    assert state.data.goal_seconds == pytest.approx(10.0)
    # distracted: no credit
    state.record_check(130.0, on_task=False, confidence=0.9, category="distraction", evidence="", source="vision", app="chrome.exe")
    assert state.data.goal_seconds == pytest.approx(10.0)
    # gap too long (100 s > 40 s cap): no credit
    state.record_check(230.0, on_task=True, confidence=0.9, category="study", evidence="", source="vision", app="onenote.exe")
    assert state.data.goal_seconds == pytest.approx(10.0)
    # normal gap again
    state.record_check(240.0, on_task=True, confidence=0.9, category="study", evidence="", source="vision", app="onenote.exe")
    assert state.data.goal_seconds == pytest.approx(20.0)


def test_goal_reached_needs_confirmation_then_unlocks():
    state = make_state(RulesConfig(goal_minutes=5, reward_minutes=20))
    state.record_check(1000.0, on_task=True, confidence=0.9, category="study", evidence="", source="vision", app="onenote.exe")
    state.data.goal_seconds = 295.0
    events = state.record_check(1005.0, on_task=True, confidence=0.9, category="study", evidence="", source="vision", app="onenote.exe")
    assert "goal_reached" in events
    assert state.data.goal_seconds == 300.0
    assert state.data.goal_met_pending_confirm is True
    assert state.state(1005.0) == State.STUDYING
    # checks stop while waiting for confirmation
    assert state.monitoring_active(1005.0) is False
    # extra checks give no credit
    state.record_check(1010.0, on_task=True, confidence=0.9, category="study", evidence="", source="vision", app="onenote.exe")
    assert state.data.goal_seconds == 300.0
    with pytest.raises(ValueError):
        state.confirm_finished(1010.0, "")
    events = state.confirm_finished(1010.0, "Finished exercises 1-12")
    assert events == ["unlock_goal"]
    assert state.state(1010.0) == State.UNLOCKED
    assert state.data.unlock_until == 1010.0 + 20 * 60
    assert state.monitoring_active(1010.0) is False
    # break ends -> fresh goal, back to monitoring
    events = state.refresh(1010.0 + 20 * 60 + 1)
    assert "unlock_ended" in events
    assert state.state(1011.0 + 1200) == State.MONITORING
    assert state.data.goal_seconds == 0.0
    assert state.data.goal_met_pending_confirm is False


def test_proof_based_early_unlock_and_lock_now():
    state = make_state(RulesConfig(goal_minutes=45, reward_minutes=15))
    state.record_check(100.0, on_task=True, confidence=0.9, category="study", evidence="", source="vision", app="onenote.exe")
    state.record_check(110.0, on_task=True, confidence=0.9, category="study", evidence="", source="vision", app="onenote.exe")
    events = state.confirm_finished(200.0, "Finished the essay draft", has_proof=True)
    assert events == ["unlock_proof"]
    assert state.state(200.0) == State.UNLOCKED
    assert state.data.goal_seconds == 0.0
    assert state.data.unlock_until == 200.0 + 900.0
    # checks during a break do nothing
    state.record_check(210.0, on_task=True, confidence=1.0, category="study", evidence="", source="rules", app="onenote.exe")
    assert state.data.goal_seconds == 0.0
    # lock now ends the break early
    events = state.lock_now(300.0)
    assert events == ["locked"]
    assert state.state(300.0) == State.MONITORING


def test_pause_with_friction_and_resume():
    state = make_state()
    with pytest.raises(ValueError):
        state.pause(100.0, 20, "a long enough reason")
    with pytest.raises(ValueError):
        state.pause(100.0, 15, "too short")
    events = state.pause(100.0, 15, "Answering my teacher's message")
    assert events == ["pause_started"]
    assert state.state(100.0) == State.PAUSED
    assert state.monitoring_active(100.0) is False
    state.record_check(110.0, on_task=True, confidence=1.0, category="study", evidence="", source="rules", app="onenote.exe")
    assert state.data.goal_seconds == 0.0
    # pauses end by themselves
    assert state.refresh(100.0 + 900.0 + 1) == ["pause_ended"]
    assert state.state(1000.0) == State.MONITORING
    # manual resume
    state.pause(2000.0, 30, "Short errand outside the house")
    assert state.resume(2010.0) == ["resumed"]
    assert state.state(2010.0) == State.MONITORING


def test_snapshot_fields():
    state = make_state(RulesConfig(goal_minutes=10, reward_minutes=20))
    state.record_check(100.0, on_task=True, confidence=0.9, category="study", evidence="", source="vision", app="onenote.exe")
    state.record_check(130.0, on_task=True, confidence=0.9, category="study", evidence="", source="vision", app="onenote.exe")
    snap = state.snapshot(130.0)
    assert snap["state"] == "studying"
    assert snap["goal_target_seconds"] == 600.0
    assert 0.0 < snap["progress"] < 1.0
    assert snap["last_result"]["app"] == "onenote.exe"


# ---------------------------------------------------------------- history
def test_history_metadata_log(tmp_path):
    history = History(tmp_path / "history.jsonl")
    history.add("nudge", app="chrome.exe", nudge="Back to work")
    history.add("pause", minutes=15, reason="A valid reason here")
    history.add("nudge", app="steam.exe", nudge="Later")
    nudges = history.recent(10, kind="nudge")
    assert [n["app"] for n in nudges] == ["steam.exe", "chrome.exe"]
    assert len(history.recent(10)) == 3
    history.clear()
    assert history.recent(10) == []
