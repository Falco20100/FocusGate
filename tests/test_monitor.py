"""Monitor engine tests with fake capture, AI, enforcer and notifier."""

from __future__ import annotations

from focusgate.ai.runtime import AIError
from focusgate.core.history import History
from focusgate.core.models import AppConfig, Classification, RulesConfig
from focusgate.core.monitor import MonitorEngine
from focusgate.core.secrets import SecretStore
from focusgate.core.state import PersistedState, State, StudyState
from focusgate.win.capture import Screenshot
from focusgate.win.window import ActiveWindow


class FakeAI:
    def __init__(self, result=None, error=None, nudge="Open your notes again.", nudge_error=None):
        self.result = result
        self.error = error
        self.nudge_text = nudge
        self.nudge_error = nudge_error
        self.classify_calls = 0
        self.classify_kwargs: dict = {}
        self.nudge_kwargs: dict = {}

    async def classify(self, provider, api_key, **kwargs):
        self.classify_calls += 1
        self.classify_kwargs = kwargs
        if self.error:
            raise self.error
        return self.result

    async def nudge(self, provider, api_key, *, app, task, tone="", context=""):
        self.nudge_kwargs = {"app": app, "task": task, "tone": tone, "context": context}
        if self.nudge_error:
            raise self.nudge_error
        return self.nudge_text


class Harness:
    def __init__(self, tmp_path, rules: RulesConfig, ai: FakeAI, *, locked: bool = False, screenshot=None,
                 knowledge=None, prompt_fn=None, tab_report_fn=None):
        # Tests written before the close warning existed expect an instant close.
        if "close_warning_s" not in rules.model_fields_set:
            rules.close_warning_s = 0
        self.cfg = AppConfig(rules=rules)
        self.cfg.task_description = "Calculus homework"
        self.now = [1000.0]
        self.win = ActiveWindow(hwnd=11, pid=22, exe="chrome.exe", title="Untitled")
        self.enforced: list = []
        self.notified: list = []
        self.prompts: list = []
        self.captures = 0
        self.locked = locked
        self.screenshot = screenshot
        self.state = StudyState(
            rules=lambda: self.cfg.rules, path=tmp_path / "state.json", data=PersistedState()
        )
        self.history = History(tmp_path / "history.jsonl")
        self.engine = MonitorEngine(
            config_getter=lambda: self.cfg,
            state=self.state,
            history=self.history,
            secrets=SecretStore(path=tmp_path / "secrets.dat"),
            capture_fn=self._capture,
            window_fn=lambda: self.win,
            enforce_fn=self._enforce,
            notify_fn=lambda t, b, o: self.notified.append((t, b, o)),
            locked_fn=lambda: self.locked,
            ai=ai,
            knowledge=knowledge,
            prompt_fn=prompt_fn or self.prompts.append,
            tab_report_fn=tab_report_fn,
            clock=lambda: self.now[0],
        )

    def _capture(self, win):
        self.captures += 1
        return self.screenshot

    def _enforce(self, hwnd, pid, exe, action, strict):
        self.enforced.append((hwnd, pid, exe, action, strict))
        return {"close": "closed", "close_tab": "tab_closed"}.get(action, "minimized")


def test_blocked_app_is_closed_nudged_and_logged(tmp_path):
    rules = RulesConfig(blocked=["steam.exe"], custom_nudges=["Take a break from Steam"], goal_minutes=5)
    ai = FakeAI(result=Classification(on_task=True, confidence=1.0, category="study", evidence="", source="vision"))
    h = Harness(tmp_path, rules, ai)
    h.win = ActiveWindow(hwnd=1, pid=2, exe="steam.exe", title="Steam")

    delay = h.engine._step()
    assert delay == 1.5  # quick follow-up check after acting
    assert h.enforced == [(1, 2, "steam.exe", "close", False)]
    assert h.notified == [("Back to work", "Take a break from Steam", True)]
    assert ai.classify_calls == 0  # blocked list is a fast path
    assert h.captures == 0

    snap = h.engine.snapshot()
    assert snap["state"] == "monitoring"
    assert snap["last_result"]["on_task"] is False
    assert snap["last_result"]["action"] == "closed"
    assert snap["today_nudges"] == 1
    nudges = h.history.recent(10, kind="nudge")
    assert len(nudges) == 1
    assert nudges[0]["app"] == "steam.exe"
    assert nudges[0]["action"] == "closed"
    assert nudges[0]["nudge"] == "Take a break from Steam"
    assert nudges[0]["source"] == "rules"

    # same app again inside the cooldown: no second close, no second nudge
    h.now[0] += 1.5
    h.engine._step()
    assert len(h.enforced) == 1
    assert len(h.notified) == 1
    assert h.history.recent(10, kind="nudge")[0]["action"] == "cooldown"

    # allowed app then earns credit for the elapsed time
    h.cfg.rules.allowed_apps = ["onenote.exe"]
    h.now[0] += 10
    h.win = ActiveWindow(hwnd=5, pid=6, exe="onenote.exe", title="Calculus notes")
    h.engine._step()
    assert h.state.data.goal_seconds > 0
    assert h.engine.snapshot()["state"] == "studying"


def test_minimize_action_setting(tmp_path):
    rules = RulesConfig(blocked=["discord.exe"], action="minimize", custom_nudges=["Close Discord."])
    h = Harness(tmp_path, rules, FakeAI())
    h.win = ActiveWindow(hwnd=3, pid=4, exe="discord.exe", title="Discord")
    h.engine._step()
    assert h.enforced == [(3, 4, "discord.exe", "minimize", False)]
    assert h.history.recent(10, kind="nudge")[0]["action"] == "minimized"


def test_browser_minimize_action_keeps_browser(tmp_path):
    rules = RulesConfig(blocked=["chrome.exe"], action="minimize", custom_nudges=["Back."])
    h = Harness(tmp_path, rules, FakeAI())
    h.win = ActiveWindow(hwnd=3, pid=4, exe="chrome.exe", title="Distraction")
    h.engine._step()
    assert h.enforced == [(3, 4, "chrome.exe", "minimize", False)]
    assert h.history.recent(10, kind="nudge")[0]["action"] == "minimized"


def test_ai_failure_uses_title_fallback(tmp_path):
    rules = RulesConfig(fallback_keywords=["youtube"], custom_nudges=["Back to work now."])
    ai = FakeAI(error=AIError("Connection refused"))
    shot = Screenshot(jpeg=b"jpeg", width=10, height=10, is_black=False)
    h = Harness(tmp_path, rules, ai, screenshot=shot)
    h.win = ActiveWindow(hwnd=7, pid=8, exe="chrome.exe", title="Funny cats - YouTube")

    h.engine._step()
    snap = h.engine.snapshot()
    assert snap["last_error"] == "Connection refused"
    assert snap["last_scan_ok"] is False
    assert h.enforced == [(7, 8, "chrome.exe", "close_tab", False)]
    entry = h.history.recent(10, kind="nudge")[0]
    assert entry["source"] == "fallback"
    assert entry["action"] == "tab_closed"
    assert h.state.data.goal_seconds == 0


def test_browser_distraction_closes_only_the_tab(tmp_path):
    from focusgate.win.enforcer import target_action

    assert target_action("chrome.exe", "close") == "close_tab"
    assert target_action("FIREFOX.EXE", "close") == "close_tab"
    assert target_action("msedge.exe", "minimize") == "minimize"
    assert target_action("steam.exe", "close") == "close"

    rules = RulesConfig(fallback_keywords=["youtube"], custom_nudges=["Back to work now."])
    ai = FakeAI(error=AIError("Connection refused"))
    shot = Screenshot(jpeg=b"jpeg", width=10, height=10, is_black=False)
    h = Harness(tmp_path, rules, ai, screenshot=shot)
    h.win = ActiveWindow(hwnd=21, pid=22, exe="firefox.exe", title="Funny cats - YouTube")
    h.engine._step()
    assert h.enforced == [(21, 22, "firefox.exe", "close_tab", False)]
    assert h.history.recent(10, kind="nudge")[0]["action"] == "tab_closed"


def test_browser_close_warning_says_tab(tmp_path):
    rules = RulesConfig(fallback_keywords=["youtube"], close_warning_s=10, custom_nudges=["Back."])
    ai = FakeAI(error=AIError("Connection refused"))
    shot = Screenshot(jpeg=b"jpeg", width=10, height=10, is_black=False)
    h = Harness(tmp_path, rules, ai, screenshot=shot)
    h.win = ActiveWindow(hwnd=21, pid=22, exe="chrome.exe", title="Funny cats - YouTube")
    h.engine._step()
    assert h.enforced == []
    assert h.prompts and h.prompts[0]["title"] == "Close this tab?"
    assert "This tab closes in 10 seconds" in h.prompts[0]["body"]


def test_ai_failure_without_keyword_match_does_not_block(tmp_path):
    ai = FakeAI(error=AIError("Connection refused"))
    shot = Screenshot(jpeg=b"jpeg", width=10, height=10, is_black=False)
    h = Harness(tmp_path, RulesConfig(), ai, screenshot=shot)
    h.win = ActiveWindow(hwnd=7, pid=8, exe="chrome.exe", title="Wikipedia")
    h.engine._step()
    assert h.enforced == []
    assert h.notified == []
    assert h.engine.snapshot()["last_error"] == "Connection refused"
    assert h.state.data.last_result is None


def test_ai_classification_credits_only_after_first_anchor(tmp_path):
    rules = RulesConfig()
    ai = FakeAI(result=Classification(
        on_task=True, confidence=0.92, category="study", evidence="Lecture slides on calculus", source="vision",
    ))
    shot = Screenshot(jpeg=b"jpeg", width=10, height=10, is_black=False)
    h = Harness(tmp_path, rules, ai, screenshot=shot)
    h.win = ActiveWindow(hwnd=7, pid=8, exe="chrome.exe", title="Lecture 3 - slides")

    h.engine._step()
    assert ai.classify_calls == 1
    assert h.state.data.goal_seconds == 0.0
    snap = h.engine.snapshot()
    assert snap["last_scan_ok"] is True
    assert snap["last_error"] is None
    assert snap["last_result"]["app"] == "chrome.exe"
    assert snap["last_result"]["source"] == "vision"

    h.now[0] += 12
    h.engine._step()
    assert h.state.data.goal_seconds == 12.0
    assert h.engine.snapshot()["state"] == "studying"
    assert h.enforced == []


def test_black_screenshot_is_skipped_and_gets_no_credit(tmp_path):
    ai = FakeAI(result=Classification(on_task=True, confidence=0.9, category="study", evidence="", source="vision"))
    shot = Screenshot(jpeg=b"jpeg", width=10, height=10, is_black=True)
    h = Harness(tmp_path, RulesConfig(), ai, screenshot=shot)
    h.win = ActiveWindow(hwnd=7, pid=8, exe="vlc.exe", title="Protected video")
    h.engine._step()
    h.now[0] += 10
    h.engine._step()
    assert ai.classify_calls == 0
    assert h.state.data.goal_seconds == 0.0
    assert h.engine.snapshot()["last_result"]["category"] == "unknown"


def test_goal_reached_pauses_checks_until_confirmed(tmp_path):
    rules = RulesConfig(goal_minutes=5, reward_minutes=20, allowed_apps=["onenote.exe"])
    h = Harness(tmp_path, rules, FakeAI())
    h.state.data.goal_seconds = 299.0
    h.state.data.last_check_ts = 1000.0
    h.now[0] = 1005.0
    h.win = ActiveWindow(hwnd=5, pid=6, exe="onenote.exe", title="Calculus notes")

    delay = h.engine._step()
    snap = h.engine.snapshot()
    assert snap["goal_met_pending_confirm"] is True
    assert snap["monitoring_active"] is False
    assert any(title == "Study goal reached" for title, _, _ in h.notified)
    assert h.history.recent(5, kind="goal_met")
    assert h.state.state(h.now[0]) == State.STUDYING

    # no more checks while waiting for the user
    h.now[0] += 5
    h.win = ActiveWindow(hwnd=9, pid=10, exe="chrome.exe", title="YouTube")
    delay = h.engine._step()
    assert delay == 0.5
    assert h.enforced == []
    assert h.state.data.goal_seconds == 300.0

    # confirmation starts the break
    h.engine.user_confirm_finished("Finished exercises 1-12")
    assert h.state.state(h.now[0]) == State.UNLOCKED
    assert h.state.data.goal_seconds == 0.0
    started = h.history.recent(5, kind="reward_started")
    assert started and started[0]["reason"] == "goal" and started[0]["minutes"] == 20
    proof = h.history.recent(5, kind="proof")
    assert proof and proof[0]["note"] == "Finished exercises 1-12"

    # during the break nothing is checked or enforced
    h.now[0] += 60
    assert h.engine._step() == 0.5
    assert h.enforced == []


def test_locked_screen_pauses_credit(tmp_path):
    rules = RulesConfig(allowed_apps=["onenote.exe"], interval_min_s=5, interval_max_s=20)
    h = Harness(tmp_path, rules, FakeAI(), locked=True)
    h.win = ActiveWindow(hwnd=5, pid=6, exe="onenote.exe", title="Notes")
    assert h.engine._step() == 1.0
    assert h.state.data.last_check_ts is None
    h.locked = False
    h.now[0] += 2
    h.engine._step()
    assert h.state.data.last_check_ts == 1002.0
    h.now[0] += 5
    h.engine._step()
    assert h.state.data.goal_seconds == 5.0


def test_pause_with_reason_stops_checks(tmp_path):
    rules = RulesConfig(allowed_apps=["onenote.exe"])
    h = Harness(tmp_path, rules, FakeAI())
    h.win = ActiveWindow(hwnd=5, pid=6, exe="onenote.exe", title="Notes")
    h.engine.user_pause(15, "Answering my teacher's message")
    snap = h.engine.snapshot()
    assert snap["state"] == "paused"
    assert snap["pause_remaining_s"] > 0
    assert h.engine._step() == 0.5
    assert h.state.data.last_check_ts is None
    paused = h.history.recent(5, kind="pause")
    assert paused and paused[0]["minutes"] == 15
    h.engine.user_resume()
    assert h.engine.snapshot()["state"] == "monitoring"
    assert h.history.recent(5, kind="resume")


def test_nudge_generated_by_ai_when_no_custom_messages(tmp_path):
    rules = RulesConfig(blocked=["steam.exe"], custom_nudges=[])
    ai = FakeAI(nudge="Steam is not calculus. Get back to chapter 3.")
    h = Harness(tmp_path, rules, ai)
    h.win = ActiveWindow(hwnd=1, pid=2, exe="steam.exe", title="Steam")
    h.engine._step()
    assert h.notified[0][1] == "Steam is not calculus. Get back to chapter 3."
    # AI nudge generation failure -> built-in fallback text, still enforced and logged
    h2 = Harness(tmp_path / "b", RulesConfig(blocked=["steam.exe"]), FakeAI(nudge_error=AIError("down")))
    h2.win = ActiveWindow(hwnd=1, pid=2, exe="steam.exe", title="Steam")
    h2.engine._step()
    assert h2.notified and h2.notified[0][1]
    assert h2.enforced == [(1, 2, "steam.exe", "close", False)]
