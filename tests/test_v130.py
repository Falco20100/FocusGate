"""Tests for v1.3 features: site rules, private windows, trust guard, second
opinion, friction ladder, adaptive timing, weekly schedule/exam mode, language,
streaks/CSV, watchdog, update check, bridge tab verdicts."""

from __future__ import annotations

import json
import time
import urllib.request
from datetime import datetime, timedelta

import pytest

from focusgate.ai.functions import classify_system_prompt, nudge_system_prompt
from focusgate.core.browser_bridge import BrowserBridge
from focusgate.core.db import ContextDB
from focusgate.core.models import Classification, ProviderConfig, RulesConfig
from focusgate.core.monitor import FALLBACK_NUDGES_ITALIAN
from focusgate.core.rules import classify_by_rules, match_site, site_host
from focusgate.core.scheduler import exam_mode_active, format_days, parse_blocks, parse_days, within_schedule
from focusgate.core.updates import compare_versions
from focusgate.core.watchdog import read_should_restart, should_restart
from focusgate.win.capture import Screenshot
from focusgate.win.window import ActiveWindow
from test_monitor import FakeAI, Harness

SHOT = Screenshot(jpeg=b"jpeg", width=10, height=10, is_black=False)
OK_AI = Classification(on_task=True, confidence=1.0, category="study", evidence="", source="vision")


# ---------------------------------------------------------------- site rules
def test_match_site_domains_and_paths():
    assert site_host("https://www.Reddit.com/r/x") == "www.reddit.com"
    assert match_site(["reddit.com"], "https://www.reddit.com/r/x") == "reddit.com"
    assert match_site(["reddit.com"], "https://reddit.com") == "reddit.com"
    assert match_site(["reddit.com"], "https://notreddit.com") is None
    assert match_site(["youtube.com/@course"], "https://www.youtube.com/@course/lecture3") == "youtube.com/@course"
    assert match_site(["youtube.com/@course"], "https://www.youtube.com/shorts/abc") is None
    assert match_site(["reddit.com"], "") is None


def test_site_rules_order_and_precedence():
    base = dict(allowed_apps=[], blocked=["youtube", "funny"], learned={})

    # allowed site beats a blocked title word and a blocked site
    verdict = classify_by_rules(
        "chrome.exe", "YouTube", site="https://www.youtube.com/@mycourse/lecture",
        allowed_sites=["youtube.com/@mycourse"], blocked_sites=["youtube.com"], **base,
    )
    assert verdict["on_task"] is True and verdict["category"] == "study"

    # blocked site matches the real address even when the title is clean
    verdict = classify_by_rules("chrome.exe", "Home", site="https://www.reddit.com/r/all", blocked_sites=["reddit.com"], **base)
    assert verdict["on_task"] is False and "blocked sites" in verdict["evidence"]

    # private site wins over everything and has source private
    verdict = classify_by_rules(
        "chrome.exe", "YouTube", site="https://www.youtube.com/watch?v=1",
        allowed_apps=[], private_sites=["youtube.com"], blocked=["youtube"], blocked_sites=["youtube.com"],
    )
    assert verdict["source"] == "private" and verdict["category"] == "neutral"
    assert verdict["confidence"] == 0.0

    # private app wins over the blocked list
    verdict = classify_by_rules("bank.exe", "Bank", allowed_apps=[], blocked=["bank.exe"], private_apps=["bank.exe"])
    assert verdict["source"] == "private" and verdict["on_task"] is True


def test_private_site_skips_screenshot_ai_and_credit(tmp_path):
    rules = RulesConfig(private_sites=["mybank.com"], custom_nudges=["Back."])
    ai = FakeAI(result=OK_AI)
    h = Harness(tmp_path, rules, ai, screenshot=SHOT,
                tab_report_fn=lambda: {"url": "https://mybank.com/account", "title": "My bank"})
    h.win = ActiveWindow(hwnd=1, pid=2, exe="chrome.exe", title="My bank")
    h.engine._step()
    assert ai.classify_calls == 0 and h.captures == 0
    assert h.enforced == [] and h.notified == []
    snap = h.engine.snapshot()
    assert snap["last_result"]["source"] == "private"
    assert snap["last_result"]["on_task"] is True
    h.now[0] += 10
    h.engine._step()
    assert h.state.data.goal_seconds == 0.0  # private time gives no study credit


def test_private_app_skips_screenshot(tmp_path):
    rules = RulesConfig(private_apps=["bank.exe"])
    ai = FakeAI(result=OK_AI)
    h = Harness(tmp_path, rules, ai, screenshot=SHOT)
    h.win = ActiveWindow(hwnd=1, pid=2, exe="bank.exe", title="Bank")
    h.engine._step()
    assert ai.classify_calls == 0 and h.captures == 0 and h.enforced == []
    assert h.engine.snapshot()["last_result"]["source"] == "private"


# ---------------------------------------------------------------- trust guard
def test_trust_guard_needs_high_confidence_after_overrides(tmp_path):
    db = ContextDB(tmp_path / "ctx.db")
    now = 1000.0
    for _ in range(2):
        db.add_check(now, "chrome.exe", "distraction", False, 0.8, "vision")
        db.add_correction(now, "chrome.exe", "on_task", "it was the course page")
        db.add_correction(now, "chrome.exe", "distraction", "other times it was a game")
    assert "chrome.exe" not in db.learned_rules()  # tie: no learned rule, the AI still decides
    h = Harness(tmp_path, RulesConfig(close_warning_s=0), FakeAI(), knowledge=db, screenshot=SHOT)
    h.win = ActiveWindow(hwnd=7, pid=8, exe="chrome.exe", title="Course page")

    # Confident-looking but below 0.90: no close, no credit.
    h.engine.ai.result = Classification(on_task=False, confidence=0.8, category="distraction", evidence="looks like a video", source="vision")
    h.engine._step()
    assert h.enforced == []
    snap = h.engine.snapshot()
    assert snap["last_result"]["source"] == "trust" and snap["last_result"]["category"] == "unknown"
    assert "Trust guard" in snap["last_result"]["evidence"]

    # Very sure answer passes the guard and closes.
    h.engine._ai_cache.clear()
    h.now[0] += 100
    h.engine.ai.result = Classification(on_task=False, confidence=0.95, category="distraction", evidence="game stream", source="vision")
    h.engine._step()
    assert len(h.enforced) == 1


# ---------------------------------------------------------------- second opinion
def test_provider_fallback_config():
    p = ProviderConfig()
    assert p.fallback_provider() is None
    p = ProviderConfig(fallback_enabled=True, fallback_preset="dashscope", fallback_model="qwen-plus")
    fb = p.fallback_provider()
    assert fb is not None and fb.model == "qwen-plus" and fb.preset == "dashscope"
    assert fb.base_url.startswith("https://dashscope-intl.aliyuncs.com") and fb.fallback_enabled is False
    with pytest.raises(Exception):
        ProviderConfig(fallback_preset="nope")


def test_second_opinion_used_only_when_first_is_unsure(monkeypatch):
    import focusgate.ai.adapter as adapter

    calls: list[str] = []

    class FakeFocusAI:
        def __init__(self, provider, api_key=""):
            self.provider = provider

        async def classify_text(self, exe, title, task, allowed, blocked, **kwargs):
            calls.append(self.provider.model)
            if self.provider.model == "second":
                return Classification(on_task=True, confidence=0.9, category="study", evidence="notes", source="title")
            return Classification(on_task=True, confidence=0.0, category="unknown", evidence="AI not sure: blurry", source="title", sure=False)

    monkeypatch.setattr(adapter, "FocusAI", FakeFocusAI)
    engine = adapter.AIEngine(ocr_fn=lambda jpeg: "")
    main = ProviderConfig(preset="ollama", base_url="http://x", model="first", input_mode="title")
    second = ProviderConfig(preset="ollama", base_url="http://x", model="second", input_mode="title")
    result = __import__("asyncio").run(engine.classify(
        main, "", jpeg=None, exe="chrome.exe", title="Notes", task="Math", allowed=[], blocked=[],
        fallback_provider=second, fallback_key="k",
    ))
    assert calls == ["first", "second"]
    assert result.sure is True and result.category == "study"
    # without fallback the unsure verdict stays unknown
    calls.clear()
    result = __import__("asyncio").run(engine.classify(
        main, "", jpeg=None, exe="chrome.exe", title="Notes", task="Math", allowed=[], blocked=[],
    ))
    assert calls == ["first"] and result.sure is False and result.category == "unknown"


# ---------------------------------------------------------------- friction ladder
def test_friction_ladder_nudge_close_then_cooling_off(tmp_path):
    rules = RulesConfig(
        blocked=["steam.exe"], custom_nudges=["Back to work."], close_warning_s=0,
        friction_enabled=True, friction_nudge_first=True, friction_strikes=3,
        friction_cooldown_min=10, friction_window_min=60,
    )
    h = Harness(tmp_path, rules, FakeAI())
    h.win = ActiveWindow(hwnd=1, pid=2, exe="steam.exe", title="Steam")

    h.engine._step()  # strike 1: nudge only
    assert h.enforced == [] and len(h.notified) == 1
    assert h.history.recent(5, kind="nudge")[0]["action"] == "nudge_only"
    assert h.engine.snapshot()["friction_strikes"]["steam.exe"] == 1

    h.now[0] += 30
    h.engine._step()  # strike 2: normal close
    assert len(h.enforced) == 1
    assert h.engine.snapshot()["friction_cooldowns"] == []

    h.now[0] += 30
    h.engine._step()  # strike 3: cooling-off block starts, window closes again
    assert len(h.enforced) == 2
    snap = h.engine.snapshot()
    assert snap["friction_cooldowns"] and snap["friction_cooldowns"][0]["key"] == "steam.exe"
    friction_events = h.history.recent(5, kind="friction")
    assert friction_events and friction_events[0]["minutes"] == 10

    h.now[0] += 30
    h.engine._step()  # still in cooling-off: closes again at once, even inside the nudge cooldown
    assert len(h.enforced) == 3
    assert h.history.recent(5, kind="nudge")[0]["action"] == "closed"
    assert "Cooling-off" in h.history.recent(5, kind="nudge")[0]["reason"]

    h.now[0] += 10 * 60 + 1
    h.engine._step()  # cooldown expired: back to the ladder (strike 1: nudge only)
    assert len(h.enforced) == 3
    assert h.engine.snapshot()["friction_cooldowns"] == []


def test_site_cooldown_blocks_tab_not_browser(tmp_path):
    rules = RulesConfig(
        blocked_sites=["reddit.com"], custom_nudges=["Back."], close_warning_s=0,
        friction_enabled=True, friction_nudge_first=False, friction_strikes=2, friction_cooldown_min=5,
    )
    ai = FakeAI(result=OK_AI)
    h = Harness(tmp_path, rules, ai,
                tab_report_fn=lambda: {"url": "https://www.reddit.com/r/all", "title": "Reddit"})
    h.win = ActiveWindow(hwnd=7, pid=8, exe="chrome.exe", title="Reddit")

    h.engine._step()  # strike 1 (nudge_first off): site goes to the tab path, browser stays open
    assert h.enforced == []
    assert h.engine.site_block("https://www.reddit.com/r/all") is None  # no cooldown yet

    h.now[0] += 30
    h.engine._step()  # strike 2: cooling-off block starts, still no browser close
    assert h.enforced == []  # browser window is never closed for a site
    assert h.engine.site_block("https://www.reddit.com/r/all") is not None
    assert h.engine.site_block("https://old.reddit.com/r/x") is not None
    assert h.engine.site_block("https://news.ycombinator.com") is None
    assert h.history.recent(10, kind="friction")
    assert h.history.recent(5, kind="nudge")[0]["action"] == "tab_block"


def test_friction_off_keeps_old_behavior(tmp_path):
    rules = RulesConfig(blocked=["steam.exe"], close_warning_s=0)
    h = Harness(tmp_path, rules, FakeAI())
    h.win = ActiveWindow(hwnd=1, pid=2, exe="steam.exe", title="Steam")
    h.engine._step()
    assert len(h.enforced) == 1


# ---------------------------------------------------------------- adaptive timing and exam mode
def test_adaptive_delay_and_follow_up():
    h = Harness(  # noqa: F841 - harness builds the engine
        __import__("pathlib").Path(__import__("tempfile").mkdtemp()), RulesConfig(interval_min_s=10, interval_max_s=10), FakeAI()
    )
    h.engine._on_task_streak = 0
    assert h.engine._delay() == pytest.approx(10.0)
    h.engine._on_task_streak = 5
    assert h.engine._delay() == pytest.approx(16.0)
    h.engine._on_task_streak = 0
    h.engine._follow_up = True
    assert h.engine._delay() == pytest.approx(1.5)


def test_exam_mode_speeds_up_checks_and_validates_date():
    now = datetime(2026, 6, 15, 12, 0).timestamp()
    future = RulesConfig(exam_mode_until="2999-01-01")
    past = RulesConfig(exam_mode_until="2000-01-01")
    assert exam_mode_active(future, now) is True
    assert exam_mode_active(past, now) is False
    assert exam_mode_active(RulesConfig(), now) is False
    with pytest.raises(Exception):
        RulesConfig(exam_mode_until="30/06/2026")

    import pathlib
    import tempfile

    h = Harness(pathlib.Path(tempfile.mkdtemp()), RulesConfig(interval_min_s=10, interval_max_s=10, exam_mode_until="2999-01-01", adaptive_timing=False), FakeAI())
    assert h.engine._delay() == pytest.approx(6.0)


# ---------------------------------------------------------------- weekly schedule
def test_weekdays_blocks_and_validation():
    assert parse_days("mon-fri") == [0, 1, 2, 3, 4]
    assert parse_days("mon,wed,sun") == [0, 2, 6]
    assert parse_days("") == []
    assert format_days([4, 0, 1]) == "mon,tue,fri"
    assert parse_blocks("16:00-19:00, 20:30-22:00") == [(960, 1140), (1230, 1320)]
    with pytest.raises(ValueError):
        parse_days("funday")
    with pytest.raises(ValueError):
        parse_blocks("16:00-19:00-20:00")
    with pytest.raises(Exception):
        RulesConfig(schedule_blocks="25:00-26:00")
    assert RulesConfig(schedule_days="mon-fri").schedule_days == "mon,tue,wed,thu,fri"
    assert RulesConfig(schedule_blocks="8:00-19:00").schedule_blocks == "08:00-19:00"

    monday = datetime(2026, 6, 15, 12, 0)
    assert monday.weekday() == 0
    day_rules = RulesConfig(schedule_enabled=True, schedule_days="mon-fri", schedule_start="08:00", schedule_end="22:00")
    assert within_schedule(day_rules, monday.timestamp()) is True
    assert within_schedule(day_rules, (monday + timedelta(days=1)).timestamp()) is True
    assert within_schedule(day_rules, (monday + timedelta(days=5)).timestamp()) is False  # Saturday

    block_rules = RulesConfig(schedule_enabled=True, schedule_blocks="16:00-19:00, 20:30-22:00")
    at = lambda hour, minute=0: monday.replace(hour=hour, minute=minute).timestamp()
    assert within_schedule(block_rules, at(15, 30)) is False
    assert within_schedule(block_rules, at(16, 0)) is True
    assert within_schedule(block_rules, at(19, 0)) is False
    assert within_schedule(block_rules, at(20, 30)) is True
    assert within_schedule(block_rules, at(21, 59)) is True
    assert within_schedule(block_rules, at(22, 0)) is False


# ---------------------------------------------------------------- language
def test_nudge_language_prompt_and_fallback(tmp_path):
    prompt = nudge_system_prompt("Math", "Firm but kind", "", "Italiano")
    assert "Write the message in this language: Italiano." in prompt

    class LangFakeAI(FakeAI):
        async def nudge(self, provider, api_key, *, app, task, tone="", context="", language="English"):
            self.nudge_kwargs = {"language": language, "app": app}
            if self.nudge_error:
                raise self.nudge_error
            return "Torna al lavoro."

    rules = RulesConfig(blocked=["steam.exe"], custom_nudges=[], close_warning_s=0, nudge_language="Italiano")
    ai = LangFakeAI()
    h = Harness(tmp_path, rules, ai)
    h.win = ActiveWindow(hwnd=1, pid=2, exe="steam.exe", title="Steam")
    h.engine._step()
    assert h.notified and h.notified[0][1] == "Torna al lavoro."
    assert ai.nudge_kwargs["language"] == "Italiano"

    # AI nudge failure: Italian fallback message
    ai.nudge_error = RuntimeError("down")
    h.now[0] += 30
    h.engine._step()
    assert h.history.recent(5, kind="nudge")[0]["nudge"] in FALLBACK_NUDGES_ITALIAN


# ---------------------------------------------------------------- streaks and CSV
def test_streaks_weekly_goal_and_csv_export(tmp_path):
    db = ContextDB(tmp_path / "ctx.db")
    now = datetime(2026, 6, 15, 12, 0).timestamp()
    today = datetime(2026, 6, 15, 10, 0).timestamp()
    yesterday = today - 86400
    db.add_check(yesterday, "onenote.exe", "study", True, 1.0, "rules", secs=700)
    db.add_check(today, "onenote.exe", "study", True, 1.0, "rules", secs=800)
    db.add_check(today, "chrome.exe", "distraction", False, 0.9, "vision", secs=0)
    data = db.streaks(goal_minutes=10, weekly_goal_minutes=30, now=now)
    assert data["current_streak"] == 2 and data["best_streak"] >= 2
    assert data["today_met"] is True
    assert data["week_focus_seconds"] == pytest.approx(1500.0)
    assert data["weekly_progress"] == pytest.approx(min(1.0, 1500.0 / 1800.0))
    # a day without the goal stops the streak
    data2 = db.streaks(goal_minutes=20, weekly_goal_minutes=0, now=now)
    assert data2["current_streak"] == 0
    assert data2["weekly_goal_seconds"] == 0

    out = tmp_path / "checks.csv"
    count = db.export_checks_csv(out)
    assert count == 3
    text = out.read_text(encoding="utf-8-sig")
    assert text.splitlines()[0] == "time,app,category,on_task,confidence,source,focus_seconds"
    assert "chrome.exe" in text and len(text.splitlines()) == 4


def test_trust_stats_counts_overrides(tmp_path):
    db = ContextDB(tmp_path / "ctx.db")
    now = 1000.0
    db.add_check(now, "chrome.exe", "distraction", False, 0.9, "vision")
    db.add_check(now, "chrome.exe", "distraction", False, 0.9, "vision")
    db.add_correction(now, "chrome.exe", "on_task", "course")
    db.add_correction(now, "other.exe", "distraction", "game")
    stats = db.trust_stats(now=now)
    assert stats["overrides"] == 1 and stats["distracted"] == 2
    assert stats["override_rate"] == 33
    assert stats["apps"][0] == {"app": "chrome.exe", "distracted": 2, "overrides": 1, "rate": 33}
    app_stats = db.app_override_stats("chrome.exe", now=now)
    assert app_stats["overrides"] == 1 and app_stats["distracted"] == 2


# ---------------------------------------------------------------- watchdog and updates
def test_watchdog_should_restart_rules(tmp_path):
    locked = {"system": {"lock_enabled": True, "lock_hash": "pbkdf2_sha256$x", "watchdog_enabled": True}}
    unlocked = {"system": {"lock_enabled": False, "lock_hash": "", "watchdog_enabled": True}}
    no_wd = {"system": {"lock_enabled": True, "lock_hash": "x", "watchdog_enabled": False}}
    assert should_restart(locked, {"clean_shutdown": False}) is True
    assert should_restart(locked, {"clean_shutdown": True}) is False
    assert should_restart(unlocked, {"clean_shutdown": False}) is False
    assert should_restart(no_wd, {"clean_shutdown": False}) is False
    assert should_restart(None, {"clean_shutdown": False}) is False

    (tmp_path / "config.json").write_text(json.dumps(locked), encoding="utf-8")
    (tmp_path / "state.json").write_text(json.dumps({"clean_shutdown": False}), encoding="utf-8")
    assert read_should_restart(tmp_path) is True
    (tmp_path / "state.json").write_text(json.dumps({"clean_shutdown": True}), encoding="utf-8")
    assert read_should_restart(tmp_path) is False
    (tmp_path / "state.json").write_text("not json", encoding="utf-8")
    assert read_should_restart(tmp_path) is False


def test_compare_versions():
    available, message = compare_versions("1.2.1", "v1.3.0")
    assert available is True and "1.3.0" in message
    assert "1.3.0 is available" in message and "v1.3.0" not in message
    assert compare_versions("1.3.0", "1.3.0")[0] is False
    assert compare_versions("1.3.0", "1.2.9")[0] is False
    assert compare_versions("1.2.9", "1.2.10")[0] is True


def test_fetch_latest_release(monkeypatch):
    import io
    import urllib.request as urlreq

    from focusgate.core import updates

    def fake_urlopen(payload):
        class Response(io.BytesIO):
            def __enter__(self):
                return self
            def __exit__(self, *a):
                return False
        return Response(json.dumps(payload).encode("utf-8"))

    asset = {
        "name": "FocusGate-Setup-1.4.0.exe",
        "browser_download_url": "https://example.test/rel/FocusGate-Setup-1.4.0.exe",
        "size": 123,
        "digest": "sha256:ABCDEF",
    }
    monkeypatch.setattr(
        urlreq, "urlopen",
        lambda request, timeout=8: fake_urlopen(
            {"tag_name": "v1.4.0", "html_url": "https://example.test/rel", "assets": [asset]}
        ),
    )
    info = updates.fetch_latest_release("1.3.4")
    assert info.newer is True and "1.4.0" in info.message
    assert info.page_url == "https://example.test/rel"
    assert info.installer_url == "https://example.test/rel/FocusGate-Setup-1.4.0.exe"
    assert info.installer_name == "FocusGate-Setup-1.4.0.exe"
    assert info.installer_size == 123 and info.installer_sha256 == "abcdef"

    monkeypatch.setattr(
        urlreq, "urlopen",
        lambda request, timeout=8: fake_urlopen(
            {"tag_name": "v1.3.4", "html_url": "https://example.test/rel", "assets": []}
        ),
    )
    info = updates.fetch_latest_release("1.3.4")
    assert info.newer is False and "newest" in info.message and info.installer_url == ""

    monkeypatch.setattr(
        urlreq, "urlopen",
        lambda request, timeout=8: fake_urlopen({"tag_name": "", "html_url": ""}),
    )
    info = updates.fetch_latest_release("1.3.4")
    assert info.newer is False and "No release" in info.message and info.page_url == ""


def test_download_installer(tmp_path, monkeypatch):
    import hashlib
    import io
    import urllib.request as urlreq

    import pytest

    from focusgate.core import updates

    body = b"MZ" + b"\0" * 2000
    sha = hashlib.sha256(body).hexdigest()

    class Response(io.BytesIO):
        def __init__(self, data):
            super().__init__(data)
            self.headers = {"Content-Length": str(len(data))}

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(urlreq, "urlopen", lambda request, timeout=60: Response(body))
    seen: list = []
    path = updates.download_installer(
        "https://example.test/setup.exe", tmp_path, "FocusGate-Setup-9.9.9.exe", sha, seen.append, min_bytes=10
    )
    assert path.name == "FocusGate-Setup-9.9.9.exe" and path.read_bytes() == body
    assert seen and seen[-1] == 100

    # Wrong checksum: the file is removed and the download is refused.
    with pytest.raises(ValueError, match="security check"):
        updates.download_installer(
            "https://example.test/setup.exe", tmp_path, "bad.exe", "0" * 64, None, min_bytes=10
        )
    assert not (tmp_path / "bad.exe").exists()

    # Not a Windows program.
    monkeypatch.setattr(urlreq, "urlopen", lambda request, timeout=60: Response(b"hello world"))
    with pytest.raises(ValueError, match="Windows program"):
        updates.download_installer(
            "https://example.test/setup.exe", tmp_path, "tiny.exe", "", None, min_bytes=1
        )

    # Too small.
    monkeypatch.setattr(urlreq, "urlopen", lambda request, timeout=60: Response(b"MZ"))
    with pytest.raises(ValueError, match="too small"):
        updates.download_installer(
            "https://example.test/setup.exe", tmp_path, "small.exe", "", None, min_bytes=10
        )


def test_startup_update_check_signals(data_dir, monkeypatch):
    import focusgate.app as app_module
    from focusgate.core.config import save_config
    from focusgate.core.models import AppConfig, SystemConfig
    from focusgate.core.updates import ReleaseInfo

    save_config(AppConfig(onboarding_done=True, system=SystemConfig(browser_bridge_enabled=False)))
    ctrl = app_module.Controller()
    ctrl.bridge.stop = lambda: None
    available: list[tuple[str, str, str]] = []
    results: list[str] = []
    ctrl.update_available.connect(
        lambda message, page_url, installer_url: available.append((message, page_url, installer_url))
    )
    ctrl.update_result.connect(results.append)
    try:
        monkeypatch.setattr(
            app_module, "fetch_latest_release",
            lambda version: ReleaseInfo(
                True,
                "FocusGate 1.3.6 is available. You have 1.3.5.",
                "https://example.test/rel",
                "https://example.test/rel/FocusGate-Setup-1.3.6.exe",
                "FocusGate-Setup-1.3.6.exe",
            ),
        )
        ctrl._run_update_check(startup=True)
        assert available == [(
            "FocusGate 1.3.6 is available. You have 1.3.5.",
            "https://example.test/rel",
            "https://example.test/rel/FocusGate-Setup-1.3.6.exe",
        )]
        assert len(results) == 1 and "Download: https://example.test/rel" in results[0]
        assert ctrl._pending_update["installer_url"].endswith("FocusGate-Setup-1.3.6.exe")

        # Same version at start: no notice, no message, no pending update.
        available.clear()
        results.clear()
        monkeypatch.setattr(
            app_module, "fetch_latest_release",
            lambda version: ReleaseInfo(False, "FocusGate 1.3.5 is the newest version."),
        )
        ctrl._run_update_check(startup=True)
        assert available == [] and results == [] and ctrl._pending_update is None

        # Offline at start: silent. A manual check shows the error.
        def offline(version):
            raise OSError("offline")

        monkeypatch.setattr(app_module, "fetch_latest_release", offline)
        ctrl._run_update_check(startup=True)
        assert available == [] and results == []
        ctrl._run_update_check(startup=False)
        assert len(results) == 1 and "Could not check for updates" in results[0]
        assert available == []
    finally:
        ctrl.shutdown()


def test_start_update_downloads_and_refuses(data_dir, monkeypatch):
    import sys as _sys

    import focusgate.app as app_module
    from focusgate.core.config import save_config
    from focusgate.core.models import AppConfig, SystemConfig

    save_config(AppConfig(onboarding_done=True, system=SystemConfig(browser_bridge_enabled=False)))
    ctrl = app_module.Controller()
    ctrl.bridge.stop = lambda: None
    progress: list[str] = []
    done: list[str] = []
    failed: list[str] = []
    ctrl.update_progress.connect(progress.append)
    ctrl.update_downloaded.connect(done.append)
    ctrl.update_failed.connect(failed.append)
    try:
        # No update found yet: nothing to start.
        ok, message = ctrl.start_update()
        assert not ok and "Check for updates" in message

        ctrl._pending_update = {
            "message": "FocusGate 1.3.6 is available. You have 1.3.5.",
            "page_url": "https://example.test/rel",
            "installer_url": "https://example.test/rel/FocusGate-Setup-1.3.6.exe",
            "installer_name": "FocusGate-Setup-1.3.6.exe",
            "installer_sha256": "",
        }
        # Running from source: in-app update is refused.
        monkeypatch.delattr(_sys, "frozen", raising=False)
        ok, message = ctrl.start_update()
        assert not ok and "installed app" in message
        assert ctrl.approve_update()[0] is True

        # Installed app: the download reports progress and the installer path.
        monkeypatch.setattr(_sys, "frozen", True, raising=False)
        fake = data_dir / "FocusGate-Setup-1.3.6.exe"
        fake.write_bytes(b"MZ")

        def fake_download(url, dest_dir, name="", sha="", progress_fn=None, **kw):
            assert url.endswith("FocusGate-Setup-1.3.6.exe") and sha == ""
            if progress_fn:
                progress_fn(50)
                progress_fn(100)
            return fake

        monkeypatch.setattr(app_module, "download_installer", fake_download)
        ctrl._download_update(dict(ctrl._pending_update))
        assert done == [str(fake)]
        assert "Downloading update... 50%" in progress and progress[-1].startswith("Installing update")
        assert failed == []

        # A failed download reports the error and does not tell the app to install.
        done.clear()
        progress.clear()

        def failing_download(*a, **k):
            raise OSError("network is down")

        monkeypatch.setattr(app_module, "download_installer", failing_download)
        ctrl._download_update(dict(ctrl._pending_update))
        assert done == [] and failed == ["network is down"]
    finally:
        ctrl.shutdown()


def test_single_instance_mutex():
    import os
    import time as _time

    from focusgate.win.single_instance import SingleInstance

    name = f"FocusGate-Test-{os.getpid()}-{_time.time_ns()}"
    first = SingleInstance(name)
    assert first.acquired
    try:
        second = SingleInstance(name)
        assert second.acquired is False
        second.release()
        assert first.acquired
    finally:
        first.release()
    third = SingleInstance(name)
    assert third.acquired
    third.release()


def test_updater_helper_script_quotes_paths():
    from pathlib import Path

    from focusgate.win.updater import build_helper_script

    installer = Path("C:/Temp/it's/FocusGate-Setup-1.3.6.exe")
    app_exe = Path("C:/Apps/FocusGate/FocusGate.exe")
    script = build_helper_script(installer, app_exe, 4321)
    installer_text = str(installer).replace("'", "''")
    assert "Wait-Process -Id 4321 -Timeout 90" in script
    assert f"Start-Process -FilePath '{installer_text}'" in script
    assert f"Remove-Item -LiteralPath '{installer_text}'" in script
    assert "'/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART'" in script
    assert f"Start-Process -FilePath '{app_exe}'" in script


def test_update_notice_banner(data_dir, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    import focusgate.app as app_module
    from PySide6.QtWidgets import QApplication

    from focusgate.core.config import save_config
    from focusgate.core.models import AppConfig, SystemConfig
    from focusgate.ui.main_window import MainWindow

    save_config(AppConfig(onboarding_done=True, system=SystemConfig(browser_bridge_enabled=False)))
    app = QApplication.instance() or QApplication([])
    ctrl = app_module.Controller()
    ctrl.bridge.stop = lambda: None
    try:
        win = MainWindow(ctrl)
        assert win.update_banner.isHidden()
        win.show_update_notice(
            "FocusGate 1.3.6 is available. You have 1.3.5.",
            "https://example.test/rel",
            "https://example.test/rel/FocusGate-Setup-1.3.6.exe",
        )
        assert not win.update_banner.isHidden()
        assert "1.3.6" in win.update_text.text()
        assert not win.update_now_btn.isHidden()
        assert not win.update_open_btn.isHidden()
        assert win._update_url == "https://example.test/rel"
        # Update now without a found update shows a hint and keeps the banner open.
        win.update_now_btn.click()
        assert "No update is ready" in win.update_text.text()
        # Progress text disables the buttons; an error enables them again.
        win.set_update_status("Downloading update... 40%")
        assert "40%" in win.update_text.text() and not win.update_now_btn.isEnabled()
        win.set_update_error("network is down")
        assert win.update_text.text() == "Update failed: network is down"
        assert win.update_now_btn.isEnabled() and win.update_dismiss_btn.isEnabled()
        # A release without an installer: no Update now button.
        win.show_update_notice("FocusGate 1.3.6 is available. You have 1.3.5.", "https://example.test/rel", "")
        assert win.update_now_btn.isHidden()
        win.update_dismiss_btn.click()
        assert win.update_banner.isHidden()
        win.close()
        app.processEvents()
    finally:
        ctrl.shutdown()


# ---------------------------------------------------------------- browser bridge verdict
def test_bridge_returns_tab_verdict():
    bridge = BrowserBridge(port=0)
    bridge.tab_verdict_fn = lambda url, title: (
        {"action": "block", "reason": "reddit.com is blocked", "site": "reddit.com", "until_s": 90.0}
        if "reddit" in url else {"action": "allow"}
    )
    assert bridge.start() is True
    try:
        base = f"http://127.0.0.1:{bridge.port}"
        assert json.loads(urllib.request.urlopen(base + "/ping", timeout=3).read())["ok"] is True

        def post(url):
            req = urllib.request.Request(base + "/tab", data=json.dumps({"url": url, "title": "t"}).encode(), headers={"Content-Type": "application/json"})
            return json.loads(urllib.request.urlopen(req, timeout=3).read())

        blocked = post("https://www.reddit.com/r/all")
        assert blocked["ok"] is True and blocked["action"] == "block"
        assert blocked["reason"] == "reddit.com is blocked" and blocked["site"] == "reddit.com"
        assert blocked["until_s"] == 90.0
        allowed = post("https://en.wikipedia.org/wiki/Calculus")
        assert allowed["ok"] is True and allowed["action"] == "allow"
    finally:
        bridge.stop()
