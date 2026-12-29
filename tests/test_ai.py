"""AI layer tests without a real provider: parsing, model mapping, mode fallback."""

from __future__ import annotations

import asyncio

import pytest

from focusgate.ai import adapter as adapter_mod
from focusgate.ai.functions import parse_classification, parse_json_object
from focusgate.ai.runtime import AIError, VisionUnsupported, looks_multimodal, resolve_model
from focusgate.core.models import Classification, Nudge, ProviderConfig


def test_parse_json_object_handles_fences_and_noise():
    assert parse_json_object('{"a": 1}') == {"a": 1}
    assert parse_json_object('```json\n{"a": 2}\n```') == {"a": 2}
    assert parse_json_object('Here you go: {"a": 3} thanks') == {"a": 3}
    with pytest.raises(AIError):
        parse_json_object("no json here")
    with pytest.raises(AIError):
        parse_json_object("")


def test_parse_classification_normalises():
    c = parse_classification('{"on_task": "false", "confidence": 3, "category": "DISTRACTION", "evidence": "YouTube feed"}', "vision")
    assert c.on_task is False and c.confidence == 1.0 and c.category == "distraction" and c.source == "vision"
    c2 = parse_classification('{"on_task": true, "confidence": 0.8, "category": "weird", "evidence": ""}', "title")
    assert c2.on_task is True and c2.category == "unknown" and c2.evidence
    # category distraction always wins over on_task
    c3 = parse_classification('{"on_task": true, "confidence": 0.5, "category": "distraction", "evidence": "game"}', "ocr")
    assert c3.on_task is False


def test_parse_classification_self_check_fields():
    from focusgate.ai.functions import classify_system_prompt

    prompt = classify_system_prompt("Calculus", [], [])
    assert '"observed"' in prompt and '"sure"' in prompt
    assert "set sure to false" in prompt

    # new fields parsed, defaults when a model omits them
    c = parse_classification(
        '{"on_task": true, "confidence": 0.9, "category": "study", "evidence": "notes", '
        '"observed": "one note page with integrals", "sure": true}', "vision")
    assert c.sure is True and c.observed == "one note page with integrals"
    old = parse_classification('{"on_task": false, "confidence": 0.9, "category": "distraction", "evidence": "game"}', "title")
    assert old.sure is True and old.observed == "" and old.on_task is False
    # unsure verdict never blocks and earns no credit
    unsure = parse_classification(
        '{"on_task": false, "confidence": 0.9, "category": "distraction", "evidence": "looks like a game", '
        '"observed": "a window with colourful figures", "sure": false}', "vision")
    assert unsure.sure is False and unsure.on_task is True
    assert unsure.category == "unknown" and unsure.confidence == 0.0
    assert unsure.evidence == "AI not sure: a window with colourful figures"
    assert unsure.observed == "a window with colourful figures"
    unsure_text = parse_classification('{"on_task": false, "confidence": 0.8, "category": "distraction", "evidence": "x", "sure": "false"}', "title")
    assert unsure_text.sure is False and unsure_text.on_task is True


def test_resolve_model_strings():
    assert resolve_model(ProviderConfig(preset="ollama", model="llama3.2")) == "ollama_chat/llama3.2"
    assert resolve_model(ProviderConfig(preset="ollama", model="ollama_chat/qwen2.5vl:3b")) == "ollama_chat/qwen2.5vl:3b"
    assert resolve_model(ProviderConfig(preset="openai", model="gpt-4o-mini")) == "gpt-4o-mini"
    assert resolve_model(ProviderConfig(preset="anthropic", model="claude-3-5-haiku-latest")) == "anthropic/claude-3-5-haiku-latest"
    assert resolve_model(ProviderConfig(preset="gemini", model="gemini-2.0-flash")) == "gemini/gemini-2.0-flash"
    assert resolve_model(ProviderConfig(preset="openrouter", model="openai/gpt-4o-mini")) == "openrouter/openai/gpt-4o-mini"
    assert resolve_model(ProviderConfig(preset="groq", model="llama-3.3-70b-versatile")) == "groq/llama-3.3-70b-versatile"
    assert resolve_model(ProviderConfig(preset="llamacpp", model="local-model")) == "openai/local-model"
    assert resolve_model(ProviderConfig(preset="custom", model="openai/my-model")) == "openai/my-model"
    with pytest.raises(AIError):
        resolve_model(ProviderConfig(preset="ollama", model="  "))


def test_vision_hint():
    assert looks_multimodal("qwen2.5vl:3b") is True
    assert looks_multimodal("gpt-4o-mini") is True
    assert looks_multimodal("llama3.2:1b") is False
    assert looks_multimodal("claude-3-5-haiku-latest") is True


class _FakeAI:
    """Stands in for FocusAI. Behaviour is set per test on the class."""

    vision_calls: list = []
    text_calls: list = []
    nudge_calls: list = []
    contexts: list = []
    nudge_kwargs: dict = {}

    def __init__(self, provider, api_key=""):
        self.provider = provider
        self.api_key = api_key

    sites: list = []

    async def classify_vision(self, jpeg, exe, title, task, allowed, blocked, context="", site=""):
        type(self).vision_calls.append(exe)
        type(self).contexts.append(context)
        type(self).sites.append(site)
        raise VisionUnsupported("model does not support image input")

    async def classify_text(self, exe, title, task, allowed, blocked, *, ocr_text="", source="title", context="", site=""):
        type(self).text_calls.append((exe, ocr_text, source))
        type(self).contexts.append(context)
        type(self).sites.append(site)
        return Classification(
            on_task=True, confidence=0.8, category="study",
            evidence=f"seen via {source}", source=source,
        )

    async def nudge(self, app, task, *, tone="", context=""):
        type(self).nudge_calls.append(app)
        type(self).nudge_kwargs = {"tone": tone, "context": context}
        return Nudge(message="Back to chapter 3.")


def test_engine_downgrades_vision_to_ocr_then_caches(monkeypatch):
    _FakeAI.vision_calls, _FakeAI.text_calls = [], []
    monkeypatch.setattr(adapter_mod, "FocusAI", _FakeAI)
    engine = adapter_mod.AIEngine(ocr_fn=lambda jpeg: "Calculus lecture notes, page 42")
    provider = ProviderConfig(preset="ollama", model="qwen2.5vl:3b", input_mode="auto")
    assert engine.effective_mode(provider) == "vision"
    result = asyncio.run(engine.classify(
        provider, "", jpeg=b"jpeg", exe="chrome.exe", title="Untitled", task="Calculus", allowed=[], blocked=[],
    ))
    assert result.source == "ocr"
    assert _FakeAI.vision_calls == ["chrome.exe"]
    assert _FakeAI.text_calls[0][1].startswith("Calculus lecture")
    # the downgrade is remembered for this model
    assert engine.effective_mode(provider) == "ocr"
    asyncio.run(engine.classify(
        provider, "", jpeg=b"jpeg", exe="chrome.exe", title="Untitled", task="Calculus", allowed=[], blocked=[],
    ))
    assert len(_FakeAI.vision_calls) == 1


def test_engine_without_ocr_text_falls_back_to_title(monkeypatch):
    _FakeAI.vision_calls, _FakeAI.text_calls = [], []
    monkeypatch.setattr(adapter_mod, "FocusAI", _FakeAI)
    engine = adapter_mod.AIEngine(ocr_fn=lambda jpeg: "")
    provider = ProviderConfig(preset="ollama", model="qwen2.5vl:3b", input_mode="auto")
    result = asyncio.run(engine.classify(
        provider, "", jpeg=b"jpeg", exe="chrome.exe", title="Lecture slides", task="Calculus", allowed=[], blocked=[],
    ))
    assert result.source == "title"
    assert engine.effective_mode(provider) == "title"


def test_engine_title_mode_never_calls_vision(monkeypatch):
    _FakeAI.vision_calls, _FakeAI.text_calls = [], []
    monkeypatch.setattr(adapter_mod, "FocusAI", _FakeAI)
    engine = adapter_mod.AIEngine(ocr_fn=lambda jpeg: "should not be used")
    provider = ProviderConfig(preset="ollama", model="qwen2.5vl:3b", input_mode="title")
    result = asyncio.run(engine.classify(
        provider, "", jpeg=b"jpeg", exe="chrome.exe", title="Lecture slides", task="Calculus", allowed=[], blocked=[],
    ))
    assert result.source == "title"
    assert _FakeAI.vision_calls == []


def test_engine_propagates_provider_errors(monkeypatch):
    class _Broken(_FakeAI):
        async def classify_text(self, *args, **kwargs):
            raise AIError("Connection refused")

    monkeypatch.setattr(adapter_mod, "FocusAI", _Broken)
    engine = adapter_mod.AIEngine(ocr_fn=lambda jpeg: "")
    provider = ProviderConfig(preset="ollama", model="llama3.2:1b", input_mode="auto")
    with pytest.raises(AIError, match="Connection refused"):
        asyncio.run(engine.classify(
            provider, "", jpeg=b"jpeg", exe="chrome.exe", title="x", task="t", allowed=[], blocked=[],
        ))


def test_engine_nudge_and_test_connection(monkeypatch):
    _FakeAI.nudge_calls, _FakeAI.text_calls, _FakeAI.contexts, _FakeAI.sites = [], [], [], []
    monkeypatch.setattr(adapter_mod, "FocusAI", _FakeAI)
    engine = adapter_mod.AIEngine(ocr_fn=lambda jpeg: "")
    provider = ProviderConfig(preset="ollama", model="llama3.2:1b")
    assert asyncio.run(engine.nudge(provider, "", app="steam.exe", task="Calculus", tone="Short and direct", context="ctx")) == "Back to chapter 3."
    assert _FakeAI.nudge_kwargs == {"tone": "Short and direct", "context": "ctx"}
    asyncio.run(engine.classify(
        provider, "", jpeg=None, exe="chrome.exe", title="x", task="Calculus", allowed=[], blocked=[],
        context="My context", site="https://example.com/page",
    ))
    assert _FakeAI.contexts[-1] == "My context"
    assert _FakeAI.sites[-1] == "https://example.com/page"
    result = asyncio.run(engine.test_connection(provider, ""))
    assert result["ok"] is True
    assert result["model"] == "ollama_chat/llama3.2:1b"
    assert result["sample"]["on_task"] is True
    assert _FakeAI.nudge_calls == ["steam.exe"]
