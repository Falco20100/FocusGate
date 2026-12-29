"""Context database, learned feedback rules and context injection tests."""

from __future__ import annotations

import pytest

from focusgate.ai.functions import classify_system_prompt, nudge_system_prompt
from focusgate.core.db import ContextDB
from focusgate.core.models import Classification, RulesConfig
from focusgate.core.rules import classify_by_rules
from focusgate.win.capture import Screenshot
from focusgate.win.window import ActiveWindow
from test_monitor import FakeAI, Harness


# ---------------------------------------------------------------- database
def test_profile_roundtrip_and_defaults(tmp_path):
    db = ContextDB(tmp_path / "ctx.db")
    assert db.get_profile()["focus"] == ""
    assert db.get_profile()["nudge_tone"] == "Firm but kind"
    assert db.context_text() == ""
    db.save_profile({
        "focus": "Calculus exam on Friday",
        "subjects": "Calculus\nPhysics",
        "resources": "onenote.exe\nKhan Academy",
        "distractions": "TikTok",
        "notes": "I take notes in OneNote during lectures",
        "nudge_tone": "Short and direct",
    })
    again = ContextDB(tmp_path / "ctx.db")  # reopened: data is on disk, not in memory
    profile = again.get_profile()
    assert profile["focus"] == "Calculus exam on Friday"
    assert profile["resources"] == "onenote.exe\nKhan Academy"
    assert again.tone() == "Short and direct"
    text = again.context_text()
    assert "Current focus: Calculus exam on Friday" in text
    assert "On-task sites and apps for me: onenote.exe Khan Academy" in text
    assert "My rules and notes: I take notes in OneNote during lectures" in text
    assert len(text) <= 1500


def test_checks_become_habits(tmp_path):
    db = ContextDB(tmp_path / "ctx.db")
    db.add_check(100.0, "Chrome.exe", "distraction", False, 0.9, "vision")
    db.add_check(110.0, "chrome.exe", "distraction", False, 0.8, "ocr")
    db.add_check(120.0, "onenote.exe", "study", True, 0.95, "rules")
    habits = {h["app"]: h for h in db.habits()}
    assert habits["chrome.exe"]["checks"] == 2
    assert habits["chrome.exe"]["distracted"] == 2
    assert habits["chrome.exe"]["on_task"] == 0
    assert habits["chrome.exe"]["last_ts"] == 110.0
    assert habits["onenote.exe"]["on_task"] == 1
    assert db.habits()[0]["app"] == "chrome.exe"  # most seen first
    # two checks are enough for an observed-pattern hint in the AI context
    text = db.context_text()
    assert "Observed pattern" in text and "chrome.exe was on-task in 0 of 2 checks" in text
    db.delete_app_history("chrome.exe")
    assert [h["app"] for h in db.habits()] == ["onenote.exe"]
    db.clear_learning()
    assert db.habits() == []


def test_feedback_teaches_rules(tmp_path):
    db = ContextDB(tmp_path / "ctx.db")
    db.add_correction(1.0, "Discord.exe", "on_task", "class group")
    assert db.learned_rules() == {"discord.exe": "on_task"}  # one line of feedback is enough
    assert db.list_corrections()[0]["app"] == "discord.exe"
    # conflicting feedback cancels out
    db.add_correction(2.0, "discord.exe", "distraction")
    assert "discord.exe" not in db.learned_rules()
    # majority wins
    db.add_correction(3.0, "discord.exe", "distraction")
    assert db.learned_rules()["discord.exe"] == "distraction"
    text = db.context_text()
    assert "discord.exe is a distraction (my feedback)" in text
    # deleting feedback removes the rule
    newest = db.list_corrections()[0]["id"]
    db.delete_correction(newest)
    assert "discord.exe" not in db.learned_rules()
    with pytest.raises(ValueError):
        db.add_correction(4.0, "  ", "on_task")
    with pytest.raises(ValueError):
        db.add_correction(4.0, "steam.exe", "maybe")


def test_feedback_appears_in_context_for_ai(tmp_path):
    db = ContextDB(tmp_path / "ctx.db")
    db.save_profile({"focus": "History essay", "nudge_tone": "Friendly"})
    db.add_correction(1.0, "khanacademy.org", "on_task", "Math practice")
    db.add_check(1.0, "chrome.exe", "distraction", False, 0.9, "vision")
    db.add_check(2.0, "chrome.exe", "distraction", False, 0.9, "vision")
    text = db.context_text()
    assert "Current focus: History essay" in text
    assert "khanacademy.org is on-task (my feedback)" in text
    assert "chrome.exe was on-task in 0 of 2 checks" in text


# ---------------------------------------------------------------- rules with learned feedback
def test_learned_rules_in_rule_engine():
    base = dict(allowed_apps=[], blocked=[], learned={"discord.exe": "on_task", "vlc.exe": "distraction"})
    on_task = classify_by_rules("Discord.exe", "Discord", **base)
    assert on_task["on_task"] is True and on_task["source"] == "learned"
    distraction = classify_by_rules("vlc.exe", "Movie", **base)
    assert distraction["on_task"] is False and distraction["source"] == "learned"
    # the explicit lists still win over learned feedback
    assert classify_by_rules("discord.exe", "Discord", allowed_apps=[], blocked=["discord.exe"], learned=base["learned"])["source"] == "rules"
    assert classify_by_rules("vlc.exe", "Movie", allowed_apps=["vlc.exe"], blocked=[], learned=base["learned"])["source"] == "rules"
    # system apps are never affected by feedback
    assert classify_by_rules("explorer.exe", "Downloads", allowed_apps=[], blocked=[], learned={"explorer.exe": "distraction"})["on_task"] is True


# ---------------------------------------------------------------- prompts
def test_prompts_include_context_and_tone():
    prompt = classify_system_prompt("Calculus", ["onenote.exe"], ["steam.exe"], "Current focus: Calculus exam Friday")
    assert "Current focus: Calculus exam Friday" in prompt
    assert "onenote.exe" in prompt and "steam.exe" in prompt
    assert '"category"' in prompt
    no_ctx = classify_system_prompt("Calculus", [], [])
    assert "Context the user gave" not in no_ctx
    nud = nudge_system_prompt("Calculus", "Short and direct", "Known distractions for me: TikTok")
    assert "Tone for your message: Short and direct" in nud
    assert "Known distractions for me: TikTok" in nud
    assert '{"message": "..."}' in nud


# ---------------------------------------------------------------- engine integration
def test_engine_sends_profile_context_and_records_habits(tmp_path):
    db = ContextDB(tmp_path / "ctx.db")
    db.save_profile({"focus": "Calculus exam on Friday", "nudge_tone": "Short and direct"})
    ai = FakeAI(result=Classification(
        on_task=True, confidence=0.9, category="study", evidence="Calculus notes", source="vision",
    ))
    shot = Screenshot(jpeg=b"jpeg", width=10, height=10, is_black=False)
    h = Harness(tmp_path, RulesConfig(), ai, screenshot=shot, knowledge=db)
    h.win = ActiveWindow(hwnd=7, pid=8, exe="chrome.exe", title="Untitled")
    h.engine._step()

    assert "Calculus exam on Friday" in ai.classify_kwargs["context"]
    habits = {x["app"]: x for x in db.habits()}
    assert habits["chrome.exe"]["checks"] == 1
    assert habits["chrome.exe"]["on_task"] == 1


def test_engine_applies_learned_feedback_rules(tmp_path):
    db = ContextDB(tmp_path / "ctx.db")
    db.add_correction(1.0, "discord.exe", "on_task", "class group")
    db.add_correction(1.0, "vlc.exe", "distraction", "movies")
    ai = FakeAI(nudge="unused")
    h = Harness(tmp_path, RulesConfig(custom_nudges=["Back to work."]), ai, knowledge=db)

    h.win = ActiveWindow(hwnd=2, pid=3, exe="discord.exe", title="Discord")
    h.engine._step()
    assert ai.classify_calls == 0  # learned on_task: fast path, no AI call
    assert h.enforced == [] and h.notified == []
    snap = h.engine.snapshot()
    assert snap["last_result"]["source"] == "learned"
    assert snap["last_result"]["on_task"] is True

    h.now[0] += 1.0
    h.win = ActiveWindow(hwnd=4, pid=5, exe="vlc.exe", title="Movie")
    h.engine._step()
    assert ai.classify_calls == 0
    assert h.enforced == [(4, 5, "vlc.exe", "close", False)]
    entry = h.history.recent(5, kind="nudge")[0]
    assert entry["source"] == "learned"
    assert entry["app"] == "vlc.exe"

    kinds = {x["app"]: x for x in db.habits()}
    assert kinds["discord.exe"]["on_task"] == 1
    assert kinds["vlc.exe"]["distracted"] == 1


def test_engine_nudge_uses_tone_and_context(tmp_path):
    db = ContextDB(tmp_path / "ctx.db")
    db.save_profile({"focus": "Calculus exam", "nudge_tone": "Short and direct"})
    ai = FakeAI(nudge="Back to chapter 3.")
    h = Harness(tmp_path, RulesConfig(blocked=["steam.exe"], custom_nudges=[]), ai, knowledge=db)
    h.win = ActiveWindow(hwnd=1, pid=2, exe="steam.exe", title="Steam")
    h.engine._step()
    assert ai.nudge_kwargs["app"] == "steam.exe"
    assert ai.nudge_kwargs["tone"] == "Short and direct"
    assert "Current focus: Calculus exam" in ai.nudge_kwargs["context"]
    assert h.notified == [("Back to work", "Back to chapter 3.", True)]
