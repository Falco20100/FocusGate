"""Tests for v1.2 features: warning, feedback buttons, budgets, schedule, cache,
browser site awareness, bridge, review, presets, lock and full backup."""

from __future__ import annotations

import json
import sqlite3
import time
import urllib.error
import urllib.request
from datetime import datetime

import pytest

from focusgate.ai.functions import classify_system_prompt
from focusgate.core.browser_bridge import BrowserBridge
from focusgate.core.db import ContextDB
from focusgate.core.lock import hash_passphrase, verify_passphrase
from focusgate.core.models import Classification, RulesConfig, parse_budgets
from focusgate.core.rules import classify_by_rules
from focusgate.core.scheduler import within_schedule
from focusgate.win.capture import Screenshot
from focusgate.win.window import ActiveWindow
from test_monitor import FakeAI, Harness


# ---------------------------------------------------------------- lock
def test_passphrase_hash_and_verify():
    stored = hash_passphrase("open-sesame")
    assert stored.startswith("pbkdf2_sha256$") and "open-sesame" not in stored
    assert verify_passphrase("open-sesame", stored) is True
    assert verify_passphrase("open-sesame ", stored) is True  # outer spaces are ignored
    assert verify_passphrase("wrong", stored) is False
    assert verify_passphrase("", stored) is False
    assert verify_passphrase("x", "garbage") is False
    assert hash_passphrase("other") != stored
    with pytest.raises(ValueError):
        hash_passphrase("abc")


# ---------------------------------------------------------------- budgets and schedule rules
def test_budget_parsing_and_validation():
    assert parse_budgets(["steam.exe=30", "Chrome.EXE = 45"]) == {"steam.exe": 30, "chrome.exe": 45}
    assert RulesConfig(budgets=["steam.exe=30"]).budgets == ["steam.exe=30"]
    for bad in (["steam.exe"], ["steam.exe=abc"], ["=30"], ["steam.exe=0"], ["steam.exe=999"]):
        with pytest.raises(Exception):
            RulesConfig(budgets=bad)
    with pytest.raises(Exception):
        RulesConfig(schedule_start="25:00")
    rules = RulesConfig(schedule_enabled=True, schedule_start="8:00", schedule_end="22:00")
    assert rules.schedule_start == "08:00"  # canonical HH:MM


def test_within_schedule_handles_day_and_overnight():
    def ts(hour: int, minute: int = 0) -> float:
        return datetime(2026, 6, 15, hour, minute).timestamp()

    day = RulesConfig(schedule_enabled=True, schedule_start="08:00", schedule_end="22:00")
    assert within_schedule(day, ts(7, 59)) is False
    assert within_schedule(day, ts(8, 0)) is True
    assert within_schedule(day, ts(21, 59)) is True
    assert within_schedule(day, ts(22, 0)) is False
    night = RulesConfig(schedule_enabled=True, schedule_start="22:00", schedule_end="06:00")
    assert within_schedule(night, ts(23, 0)) is True
    assert within_schedule(night, ts(2, 0)) is True
    assert within_schedule(night, ts(12, 0)) is False
    assert within_schedule(RulesConfig(), ts(3, 0)) is True  # disabled by default


# ---------------------------------------------------------------- close warning with feedback
def test_warning_waits_then_close_now_closes(tmp_path):
    rules = RulesConfig(blocked=["steam.exe"], close_warning_s=10, custom_nudges=["Back to work."])
    h = Harness(tmp_path, rules, FakeAI())
    h.win = ActiveWindow(hwnd=1, pid=2, exe="steam.exe", title="Steam")
    h.engine._step()

    assert h.enforced == []  # nothing closed yet
    assert h.prompts and h.prompts[-1]["kind"] == "warning"
    assert h.prompts[-1]["app"] == "steam.exe" and h.prompts[-1]["seconds"] == 10
    snap = h.engine.snapshot()
    assert snap["pending_warning"]["app"] == "steam.exe"
    assert h.history.recent(5, kind="warning")[0]["seconds"] == 10
    # a second check during the warning does not stack warnings or close
    h.now[0] += 2
    h.engine._step()
    assert len(h.prompts) == 1 and h.enforced == []

    assert h.engine.confirm_close_now() is True
    assert h.enforced == [(1, 2, "steam.exe", "close", False)]
    assert h.engine.snapshot()["pending_warning"] is None
    nudge = h.history.recent(5, kind="nudge")[0]
    assert nudge["nudge"] == "Back to work." and nudge["action"] == "closed"
    assert h.engine.confirm_close_now() is False  # nothing pending now


def test_warning_can_be_cancelled_and_teaches_the_app(tmp_path):
    db = ContextDB(tmp_path / "ctx.db")
    rules = RulesConfig(blocked=["steam.exe"], close_warning_s=10, custom_nudges=["Back to work."])
    h = Harness(tmp_path, rules, FakeAI(), knowledge=db)
    h.win = ActiveWindow(hwnd=1, pid=2, exe="steam.exe", title="Steam")
    h.engine._step()
    assert h.enforced == []

    assert h.engine.cancel_pending_on_task() is True
    assert h.enforced == []
    assert h.notified == []
    corrections = db.list_corrections()
    assert corrections and corrections[0]["app"] == "steam.exe"
    assert corrections[0]["verdict"] == "on_task"
    assert db.learned_rules()["steam.exe"] == "on_task"
    assert h.history.recent(5, kind="feedback")[0]["source"] == "warning"
    assert h.engine.snapshot()["pending_warning"] is None


def test_warning_timer_closes_after_deadline(tmp_path):
    rules = RulesConfig(blocked=["steam.exe"], close_warning_s=1, custom_nudges=["Back to work."])
    h = Harness(tmp_path, rules, FakeAI())
    h.win = ActiveWindow(hwnd=1, pid=2, exe="steam.exe", title="Steam")
    h.engine._step()
    assert h.enforced == []
    deadline = time.time() + 4.0
    while time.time() < deadline and not h.history.recent(5, kind="nudge"):
        time.sleep(0.05)
    assert h.enforced == [(1, 2, "steam.exe", "close", False)]
    assert h.history.recent(5, kind="nudge")[0]["action"] == "closed"


def test_nudge_prompt_carries_buttons_payload(tmp_path):
    rules = RulesConfig(blocked=["steam.exe"], custom_nudges=["Back to work."])
    h = Harness(tmp_path, rules, FakeAI())
    h.win = ActiveWindow(hwnd=1, pid=2, exe="steam.exe", title="Steam")
    h.engine._step()
    prompt = h.prompts[-1]
    assert prompt["kind"] == "nudge" and prompt["app"] == "steam.exe"
    assert prompt["body"] == "Back to work."
    # overlay disabled -> toast hint stays in notified, no overlay prompt
    h2 = Harness(tmp_path / "b", RulesConfig(blocked=["steam.exe"], custom_nudges=["Back."], show_overlay=False), FakeAI())
    h2.win = ActiveWindow(hwnd=1, pid=2, exe="steam.exe", title="Steam")
    h2.engine._step()
    assert h2.notified == [("Back to work", "Back.", False)]
    assert h2.prompts == []


def test_unsure_ai_verdict_does_not_close_and_gives_no_credit(tmp_path):
    from focusgate.ai.functions import parse_classification

    verdict = parse_classification(
        '{"on_task": false, "confidence": 0.9, "category": "distraction", "evidence": "maybe a game", '
        '"observed": "a blurry screen", "sure": false}', "vision")
    ai = FakeAI(result=verdict)
    shot = Screenshot(jpeg=b"jpeg", width=10, height=10, is_black=False)
    h = Harness(tmp_path, RulesConfig(custom_nudges=["Back."]), ai, screenshot=shot)
    h.win = ActiveWindow(hwnd=7, pid=8, exe="chrome.exe", title="Untitled")
    h.engine._step()
    assert ai.classify_calls == 1
    assert h.enforced == [] and h.notified == []
    snap = h.engine.snapshot()
    assert snap["last_result"]["on_task"] is True
    assert snap["last_result"]["category"] == "unknown"
    assert snap["last_result"]["evidence"] == "AI not sure: a blurry screen"
    h.now[0] += 15
    h.engine._step()
    assert h.state.data.goal_seconds == 0.0  # confidence 0 -> no study credit
    assert h.enforced == [] and h.notified == []


def test_sure_ai_verdict_still_closes_and_credits(tmp_path):
    from focusgate.ai.functions import parse_classification

    verdict = parse_classification(
        '{"on_task": false, "confidence": 0.95, "category": "distraction", "evidence": "Steam store page", '
        '"observed": "Steam summer sale page", "sure": true}', "vision")
    ai = FakeAI(result=verdict)
    shot = Screenshot(jpeg=b"jpeg", width=10, height=10, is_black=False)
    h = Harness(tmp_path, RulesConfig(custom_nudges=["Back."]), ai, screenshot=shot)
    h.win = ActiveWindow(hwnd=7, pid=8, exe="chrome.exe", title="Steam Summer Sale")
    h.engine._step()
    assert h.enforced == [(7, 8, "chrome.exe", "close_tab", False)]
    assert h.engine.snapshot()["last_result"]["observed"] == "Steam summer sale page"


# ---------------------------------------------------------------- AI verdict cache
def test_ai_verdict_is_cached_for_same_app_and_title(tmp_path):
    ai = FakeAI(result=Classification(on_task=True, confidence=0.9, category="study", evidence="Notes", source="vision"))
    shot = Screenshot(jpeg=b"jpeg", width=10, height=10, is_black=False)
    h = Harness(tmp_path, RulesConfig(ai_cache_minutes=10), ai, screenshot=shot)
    h.win = ActiveWindow(hwnd=7, pid=8, exe="chrome.exe", title="Calculus notes")
    h.engine._step()
    assert ai.classify_calls == 1
    assert h.engine.snapshot()["last_result"]["source"] == "vision"

    h.now[0] += 10
    h.engine._step()
    assert ai.classify_calls == 1  # cached, no second AI call
    snap = h.engine.snapshot()
    assert snap["last_result"]["source"] == "cache"
    assert snap["last_result"]["on_task"] is True
    assert h.state.data.goal_seconds == 10.0  # on-task time still counts

    # another title is a new question for the AI
    h.now[0] += 10
    h.win = ActiveWindow(hwnd=7, pid=8, exe="chrome.exe", title="Other page")
    h.engine._step()
    assert ai.classify_calls == 2

    # after the cache time, the same title is asked again
    h.now[0] += 11 * 60
    h.win = ActiveWindow(hwnd=7, pid=8, exe="chrome.exe", title="Calculus notes")
    h.engine._step()
    assert ai.classify_calls == 3

    # cache disabled: every check asks the AI
    ai2 = FakeAI(result=Classification(on_task=True, confidence=0.9, category="study", evidence="", source="vision"))
    h2 = Harness(tmp_path / "b", RulesConfig(ai_cache_minutes=0), ai2, screenshot=shot)
    h2.win = ActiveWindow(hwnd=7, pid=8, exe="chrome.exe", title="Calculus notes")
    h2.engine._step()
    h2.now[0] += 5
    h2.engine._step()
    assert ai2.classify_calls == 2


# ---------------------------------------------------------------- daily budgets
def test_daily_budget_turns_allowed_app_into_distraction(tmp_path):
    db = ContextDB(tmp_path / "ctx.db")
    now = 1_000_000.0  # harness clock
    from focusgate.core.monitor import day_start_ts

    day_start = day_start_ts(now)
    db.add_check(day_start + 10, "onenote.exe", "study", True, 1.0, "rules", secs=60.0)
    rules = RulesConfig(allowed_apps=["onenote.exe"], budgets=["onenote.exe=1"], custom_nudges=["Budget done."])
    h = Harness(tmp_path, rules, FakeAI(), knowledge=db)
    h.now[0] = day_start + 100
    h.win = ActiveWindow(hwnd=5, pid=6, exe="onenote.exe", title="Notes")
    h.engine._step()
    snap = h.engine.snapshot()
    assert snap["last_result"]["on_task"] is False
    assert snap["last_result"]["source"] == "budget"
    assert h.enforced == [(5, 6, "onenote.exe", "close", False)]

    # more budget time -> allowed again
    db2 = ContextDB(tmp_path / "b.db")
    db2.add_check(day_start + 10, "onenote.exe", "study", True, 1.0, "rules", secs=20.0)
    h2 = Harness(tmp_path / "b", RulesConfig(allowed_apps=["onenote.exe"], budgets=["onenote.exe=1"]), FakeAI(), knowledge=db2)
    h2.now[0] = day_start + 100
    h2.win = ActiveWindow(hwnd=5, pid=6, exe="onenote.exe", title="Notes")
    h2.engine._step()
    assert h2.engine.snapshot()["last_result"]["on_task"] is True
    assert h2.enforced == []


def test_schedule_skips_checks_outside_study_hours(tmp_path):
    now = datetime(2026, 6, 15, 23, 30).timestamp()
    rules = RulesConfig(blocked=["steam.exe"], schedule_enabled=True, schedule_start="08:00", schedule_end="22:00")
    h = Harness(tmp_path, rules, FakeAI())
    h.now[0] = now
    h.win = ActiveWindow(hwnd=1, pid=2, exe="steam.exe", title="Steam")
    assert h.engine._step() == 15.0
    assert h.enforced == [] and h.notified == []
    assert h.engine.snapshot()["within_schedule"] is False
    # inside study hours the rule applies again
    h.now[0] = datetime(2026, 6, 15, 10, 0).timestamp()
    h.engine._step()
    assert h.enforced == [(1, 2, "steam.exe", "close", False)]
    assert h.engine.snapshot()["within_schedule"] is True


# ---------------------------------------------------------------- browser site awareness
def test_browser_tab_address_helps_rules_and_ai(tmp_path):
    url = "https://www.youtube.com/watch?v=abc123"
    report = lambda: {"url": url, "title": "Algebra lecture"}  # noqa: E731
    h = Harness(tmp_path, RulesConfig(blocked=["youtube"], custom_nudges=["Back."]), FakeAI(), tab_report_fn=report)
    h.win = ActiveWindow(hwnd=3, pid=4, exe="chrome.exe", title="Algebra lecture - video")
    h.engine._step()
    assert h.enforced == [(3, 4, "chrome.exe", "close_tab", False)]
    entry = h.history.recent(5, kind="nudge")[0]
    assert entry["source"] == "rules"
    assert entry["action"] == "tab_closed"
    assert "page address" in entry["reason"].lower()
    assert h.engine.snapshot()["current_site"] == url

    # the AI prompt gets the active browser page too
    ai = FakeAI(result=Classification(on_task=True, confidence=0.9, category="study", evidence="", source="vision"))
    shot = Screenshot(jpeg=b"jpeg", width=10, height=10, is_black=False)
    h2 = Harness(tmp_path / "b", RulesConfig(), ai, screenshot=shot, tab_report_fn=report)
    h2.win = ActiveWindow(hwnd=3, pid=4, exe="chrome.exe", title="Algebra lecture")
    h2.engine._step()
    assert ai.classify_kwargs["site"] == url

    # a non-browser window ignores the tab report
    h3 = Harness(tmp_path / "c", RulesConfig(), FakeAI(), tab_report_fn=report)
    h3.win = ActiveWindow(hwnd=5, pid=6, exe="onenote.exe", title="Notes")
    h3.engine._step()
    assert h3.engine.snapshot()["current_site"] == ""
    assert classify_by_rules("onenote.exe", "Notes", allowed_apps=["onenote.exe"], blocked=[], site=url)["source"] == "rules"


def test_prompt_has_browser_page_line():
    prompt = classify_system_prompt("Math", [], [], "", site="https://www.youtube.com/watch?v=x")
    assert "Active browser page (from the FocusGate extension): https://www.youtube.com/watch?v=x" in prompt
    assert "Active browser page" not in classify_system_prompt("Math", [], [], "")


def test_browser_bridge_http_endpoints():
    bridge = BrowserBridge(port=0)
    assert bridge.start() is True
    assert bridge.running and bridge.port > 0 and bridge.latest() is None
    base = f"http://127.0.0.1:{bridge.port}"
    try:
        with urllib.request.urlopen(base + "/ping", timeout=5) as resp:
            assert resp.status == 200
            assert json.loads(resp.read())["ok"] is True
            assert resp.headers.get("Access-Control-Allow-Origin") == "*"

        body = json.dumps({"url": "https://example.com/page", "title": "Example"}).encode("utf-8")
        req = urllib.request.Request(base + "/tab", data=body, headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=5) as resp:
            assert resp.status == 200 and json.loads(resp.read())["ok"] is True
        report = bridge.latest()
        assert report["url"] == "https://example.com/page" and report["title"] == "Example"
        assert bridge.latest(max_age_s=0.0, now=report["ts"] + 30) is None  # stale report is ignored

        for bad_path in ("/nope",):
            with pytest.raises(urllib.error.HTTPError) as exc:
                urllib.request.urlopen(base + bad_path, timeout=5)
            assert exc.value.code == 404
        bad_req = urllib.request.Request(base + "/tab", data=b"not json", method="POST")
        with pytest.raises(urllib.error.HTTPError) as exc:
            urllib.request.urlopen(bad_req, timeout=5)
        assert exc.value.code == 400
        empty_req = urllib.request.Request(base + "/tab", data=b"{}", method="POST")
        with pytest.raises(urllib.error.HTTPError) as exc:
            urllib.request.urlopen(empty_req, timeout=5)
        assert exc.value.code == 400
    finally:
        bridge.stop()
    assert bridge.running is False


# ---------------------------------------------------------------- review
def test_review_aggregation(tmp_path):
    db = ContextDB(tmp_path / "ctx.db")
    now = datetime(2026, 6, 15, 15, 0).timestamp()
    today_10 = datetime(2026, 6, 15, 10, 0).timestamp()
    today_11 = datetime(2026, 6, 15, 11, 0).timestamp()
    yesterday_9 = datetime(2026, 6, 14, 9, 0).timestamp()
    old = datetime(2026, 6, 1, 9, 0).timestamp()
    db.add_check(today_10, "onenote.exe", "study", True, 1.0, "rules", secs=120.0)
    db.add_check(today_11, "onenote.exe", "study", True, 0.9, "vision", secs=60.0)
    db.add_check(today_11, "chrome.exe", "distraction", False, 0.9, "vision")
    db.add_check(today_11, "chrome.exe", "distraction", False, 0.9, "vision")
    db.add_check(yesterday_9, "onenote.exe", "study", True, 1.0, "rules", secs=300.0)
    db.add_check(old, "onenote.exe", "study", True, 1.0, "rules", secs=999.0)

    data = db.review(days=7, now=now)
    assert len(data["days"]) == 7
    assert data["days"][-1]["date"] == "2026-06-15"
    assert data["days"][-1]["focus_seconds"] == 180.0
    assert data["days"][-1]["on_task"] == 2 and data["days"][-1]["distracted"] == 2
    assert data["days"][-1]["score"] == 50
    assert data["days"][-2]["focus_seconds"] == 300.0
    assert data["today_focus_seconds"] == 180.0
    assert data["week_focus_seconds"] == 480.0  # the 1 June check is outside the window
    assert data["on_task_share"] == 60  # 3 on-task vs 2 distracted
    assert data["top_distractions"] == [{"app": "chrome.exe", "count": 2}]
    assert data["best_hour"] == 9  # one on-task check at 9; 10 and 11 also have one -> earliest kept by sort
    assert db.app_seconds_since("onenote.exe", datetime(2026, 6, 15).timestamp()) == 180.0


# ---------------------------------------------------------------- presets and backup
def test_presets_crud(tmp_path):
    db = ContextDB(tmp_path / "ctx.db")
    assert db.list_presets() == []
    db.save_preset("Math class", "Calculus chapter 3", ["onenote.exe", "khanacademy.org"], 30)
    db.save_preset("English", "Essay draft", ["libreoffice.exe"], 45)
    presets = db.list_presets()
    assert [p["name"] for p in presets] == ["English", "Math class"]
    math = next(p for p in presets if p["name"] == "Math class")
    assert math["task"] == "Calculus chapter 3" and math["allowed_apps"] == ["onenote.exe", "khanacademy.org"]
    assert math["goal_minutes"] == 30
    # same name updates in place
    db.save_preset("Math class", "Calculus chapter 4", [], 25)
    presets = db.list_presets()
    assert len(presets) == 2
    math = next(p for p in presets if p["name"] == "Math class")
    assert math["task"] == "Calculus chapter 4" and math["goal_minutes"] == 25 and math["allowed_apps"] == []
    with pytest.raises(ValueError):
        db.save_preset("  ", "x", [], 30)
    db.delete_preset(math["id"])
    assert [p["name"] for p in db.list_presets()] == ["English"]


def test_context_backup_roundtrip(tmp_path):
    now = 1_000_000.0
    src = ContextDB(tmp_path / "a.db")
    src.save_profile({"focus": "Calculus exam", "nudge_tone": "Friendly"})
    src.add_correction(now - 100, "discord.exe", "on_task", "class group")
    src.add_check(now - 60, "onenote.exe", "study", True, 0.9, "rules", secs=30.0)
    src.save_preset("Math", "Calculus", ["onenote.exe"], 30)
    exported = src.export_context()

    dst = ContextDB(tmp_path / "b.db")
    dst.save_profile({"focus": "Old focus", "nudge_tone": "Short and direct"})
    dst.import_context(json.loads(json.dumps(exported)))
    assert dst.get_profile()["focus"] == "Calculus exam"
    assert dst.get_profile()["nudge_tone"] == "Friendly"
    assert dst.learned_rules() == {"discord.exe": "on_task"}
    assert dst.habits()[0]["app"] == "onenote.exe"
    assert dst.review(days=7, now=now)["week_focus_seconds"] == 30.0
    assert [p["name"] for p in dst.list_presets()] == ["Math"]

    # a bad backup is rejected and old data stays (transaction rollback)
    bad = {"profile": {"focus": "Should not stay"}, "corrections": [{"app": "x.exe", "verdict": "maybe"}]}
    with pytest.raises(ValueError):
        dst.import_context(bad)
    assert dst.get_profile()["focus"] == "Calculus exam"
    assert dst.learned_rules() == {"discord.exe": "on_task"}
    with pytest.raises(ValueError):
        dst.import_context(["not", "a", "dict"])


def test_old_database_gets_secs_column(tmp_path):
    path = tmp_path / "old.db"
    conn = sqlite3.connect(str(path))
    conn.executescript(
        """
        CREATE TABLE checks (
            id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, app TEXT NOT NULL,
            category TEXT, on_task INTEGER NOT NULL, confidence REAL, source TEXT
        );
        INSERT INTO checks(ts, app, category, on_task, confidence, source)
        VALUES(100.0, 'chrome.exe', 'study', 1, 0.9, 'vision');
        """
    )
    conn.commit()
    conn.close()
    db = ContextDB(path)
    db.add_check(200.0, "chrome.exe", "study", True, 0.9, "vision", secs=25.0)
    assert db.app_seconds_since("chrome.exe", 0.0) == 25.0
    assert db.habits()[0]["checks"] == 2
