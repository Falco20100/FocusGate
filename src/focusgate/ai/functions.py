"""The two tinyllm calls: classify_state and generate_nudge.

Both are tinyllm ``LiteLLM`` functions. Messages are tinyllm ``Message`` /
``Text`` / ``Image`` objects, so the same code path serves every provider
(LiteLLM model string) and multimodal input (image_url data URL in memory).
"""

from __future__ import annotations

import asyncio
import base64
import json
import re
from typing import Any

from ..core.models import Classification, Nudge, ProviderConfig
from . import runtime
from .runtime import AIError, VisionUnsupported

_MAX_TOKENS = 280
_JSON_OBJECT = re.compile(r"\{.*\}", re.DOTALL)


def _tinyllm():
    """Import tinyllm lazily, after the runtime config exists."""
    runtime.ensure_tinyllm_config()
    try:
        from tinyllm.llms.lite_llm import LiteLLM
        from tinyllm.util.message import Image as TImage
        from tinyllm.util.message import Message, Text

        return LiteLLM, Message, Text, TImage
    except Exception as exc:  # pragma: no cover - depends on environment
        raise AIError(f"tinyllm could not be loaded: {type(exc).__name__}: {exc}") from exc


# --------------------------------------------------------------------- prompts
def classify_system_prompt(
    task: str, allowed: list[str], blocked: list[str], context: str = "", site: str = ""
) -> str:
    allowed_txt = ", ".join(allowed) if allowed else "none listed"
    blocked_txt = ", ".join(blocked) if blocked else "none listed"
    prompt = (
        "You are FocusGate, a strict but fair focus classifier for a self-management app.\n"
        f"The user's declared task is: \"{task}\".\n"
        f"Apps/titles the user marked as allowed: {allowed_txt}.\n"
        f"Apps/titles the user marked as blocked: {blocked_txt}.\n"
        + (f"Active browser page (from the FocusGate extension): {site[:300]}\n" if (site or "").strip() else "")
        +
        "Decide if the current screen activity is ON-TASK (study, homework, research, "
        "writing, coding, class video calls, educational videos that match the task) or "
        "DISTRACTED (entertainment, short videos, social media, games, shopping, gossip, "
        "unrelated browsing).\n"
        "If the task itself is about one of those topics, judge by the specific content.\n"
        "If the screen shows no clear activity or is unreadable, use category unknown and "
        "set on_task to true.\n"
        "Check your own answer: set sure to false when the screen is unclear, when only the "
        "window title is known and it is ambiguous, or when the activity could be study and "
        "distraction at the same time. When sure is false, the app does not close anything.\n"
    )
    context = (context or "").strip()
    if context:
        prompt += (
            "Context the user gave about their study and habits. Use it to judge better: "
            "if it says something is on-task for this user, treat it as on-task unless the "
            "screen clearly shows something unrelated.\n"
            f"{context[:1500]}\n"
        )
    prompt += (
        "Reply with ONE JSON object and nothing else, with exactly these keys:\n"
        "{\"on_task\": true or false, \"confidence\": number from 0 to 1, "
        "\"category\": \"study\" or \"neutral\" or \"distraction\" or \"unknown\", "
        "\"evidence\": \"one short sentence about what you saw\", "
        "\"observed\": \"what is actually visible on screen, at most 15 words\", "
        "\"sure\": true or false}"
    )
    return prompt


def nudge_system_prompt(task: str, tone: str = "", context: str = "", language: str = "English") -> str:
    tone = (tone or "").strip() or "Firm but kind"
    language = (language or "").strip() or "English"
    prompt = (
        "You are FocusGate, a focus coach.\n"
        f"The user's declared task is: \"{task}\".\n"
        f"Tone for your message: {tone}.\n"
        f"Write the message in this language: {language}.\n"
        "The user just got distracted. Write ONE short nudge message that tells them to "
        "stop and get back to their task.\n"
        "Rules: at most 160 characters, one or two sentences, no emojis, no hashtags, "
        "do not insult the user, mention the distracting app or site if it is known.\n"
    )
    context = (context or "").strip()
    if context:
        prompt += (
            "Context about the user (use it to make the nudge personal, do not list it):\n"
            f"{context[:1200]}\n"
        )
    prompt += "Reply with ONE JSON object and nothing else: {\"message\": \"...\"}"
    return prompt


# --------------------------------------------------------------------- parsing
def parse_json_object(text: str) -> dict[str, Any]:
    """Extract the first JSON object from a model reply."""
    if not text:
        raise AIError("The model returned an empty reply.")
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```[a-zA-Z]*\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError:
        match = _JSON_OBJECT.search(cleaned)
        if not match:
            raise AIError("The model reply was not valid JSON.")
        try:
            data = json.loads(match.group(0))
        except json.JSONDecodeError as exc:
            raise AIError("The model reply was not valid JSON.") from exc
    if not isinstance(data, dict):
        raise AIError("The model reply was not a JSON object.")
    return data


def _as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    return str(value).strip().lower() in {"true", "yes", "1", "on_task", "on-task"}


def parse_classification(text: str, source: str) -> Classification:
    data = parse_json_object(text)
    category = str(data.get("category", "unknown")).strip().lower()
    if category not in ("study", "neutral", "distraction", "unknown"):
        category = "unknown"
    try:
        confidence = float(data.get("confidence", 0.5))
    except (TypeError, ValueError):
        confidence = 0.5
    confidence = max(0.0, min(1.0, confidence))
    on_task = _as_bool(data.get("on_task", category in ("study", "neutral", "unknown")))
    if category == "distraction":
        on_task = False
    evidence = str(data.get("evidence", "")).strip()[:200] or "No reason given."
    observed = str(data.get("observed", "")).strip()[:200]
    sure = _as_bool(data.get("sure", True)) if "sure" in data else True
    if not sure:
        # The model checked itself and is not sure: do not close anything and give no credit.
        on_task = True
        confidence = 0.0
        category = "unknown"
        evidence = ("AI not sure: " + (observed or evidence))[:200]
    return Classification(
        on_task=on_task, confidence=confidence, category=category, evidence=evidence,
        source=source, observed=observed, sure=sure,
    )


_VISION_ERROR_HINTS = (
    "image", "vision", "multimodal", "image_url", "does not support", "unsupported content",
    "invalid content", "content type", "not a vision",
)


def _looks_like_vision_error(exc: Exception) -> bool:
    text = str(exc).lower()
    return any(hint in text for hint in _VISION_ERROR_HINTS)


def _short_error(message: str) -> str:
    """Keep the useful last line of a tinyllm traceback."""
    lines = [ln.strip() for ln in str(message).strip().splitlines() if ln.strip()]
    short = lines[-1] if lines else "unknown error"
    return short[:300]


# --------------------------------------------------------------------- the AI client
class FocusAI:
    """Calls the tinyllm functions for one provider configuration."""

    def __init__(self, provider: ProviderConfig, api_key: str = "") -> None:
        self.provider = provider
        self.api_key = api_key

    async def _call(self, messages: list[Any], max_tokens: int = _MAX_TOKENS) -> str:
        LiteLLM, _, _, _ = _tinyllm()
        model = runtime.resolve_model(self.provider)
        runtime.apply_env(self.provider, self.api_key)
        llm = LiteLLM(name="focusgate")
        try:
            result = await asyncio.wait_for(
                llm(messages=messages, model=model, temperature=0, max_tokens=max_tokens),
                timeout=float(self.provider.timeout_s),
            )
        except asyncio.TimeoutError as exc:
            raise AIError(f"The provider did not answer within {self.provider.timeout_s} seconds.") from exc
        except AIError:
            raise
        except Exception as exc:
            raise AIError(f"{type(exc).__name__}: {str(exc)[:200]}") from exc
        if not isinstance(result, dict) or result.get("status") != "success":
            message = result.get("message", "Provider call failed.") if isinstance(result, dict) else "Provider call failed."
            raise AIError(_short_error(message))
        try:
            return result["output"]["message"]["content"] or ""
        except (KeyError, TypeError) as exc:
            raise AIError("The provider returned an unexpected response.") from exc

    # -- function 1: classify_state
    async def classify_vision(
        self, jpeg: bytes, exe: str, title: str, task: str, allowed: list[str], blocked: list[str],
        context: str = "", site: str = "",
    ) -> Classification:
        _, Message, Text, TImage = _tinyllm()
        data_url = "data:image/jpeg;base64," + base64.b64encode(jpeg).decode("ascii")
        user_text = (
            f"Active window app: {exe or 'unknown'}\n"
            f"Active window title: {title or '(no title)'}\n"
            + (f"Active browser page: {site}\n" if (site or "").strip() else "")
            + "A screenshot of the active screen is attached. Classify the activity."
        )
        messages = [
            Message(role="system", content=classify_system_prompt(task, allowed, blocked, context, site)),
            Message(role="user", content=[Text(user_text), TImage(data_url)]),
        ]
        try:
            reply = await self._call(messages)
        except AIError as exc:
            if _looks_like_vision_error(exc):
                raise VisionUnsupported(str(exc)) from exc
            raise
        return parse_classification(reply, "vision")

    async def classify_text(
        self,
        exe: str,
        title: str,
        task: str,
        allowed: list[str],
        blocked: list[str],
        *,
        ocr_text: str = "",
        source: str = "title",
        context: str = "",
        site: str = "",
    ) -> Classification:
        _, Message, _, _ = _tinyllm()
        lines = [
            f"Active window app: {exe or 'unknown'}",
            f"Active window title: {title or '(no title)'}",
        ]
        if (site or "").strip():
            lines.append(f"Active browser page: {site}")
        if ocr_text:
            lines.append(f"Text recognised on screen (OCR, may be noisy):\n{ocr_text[:1200]}")
            lines.append("Classify the activity from the window and the screen text.")
        else:
            lines.append("No screenshot is available. Classify the activity from the window app and title only.")
        messages = [
            Message(role="system", content=classify_system_prompt(task, allowed, blocked, context, site)),
            Message(role="user", content="\n".join(lines)),
        ]
        reply = await self._call(messages)
        return parse_classification(reply, source)

    # -- function 2: generate_nudge
    async def nudge(self, app: str, task: str, *, tone: str = "", context: str = "", language: str = "English") -> Nudge:
        _, Message, _, _ = _tinyllm()
        user = (
            f"The user was just distracted by: {app or 'an unknown app'}.\n"
            "Write the nudge message as JSON."
        )
        messages = [
            Message(role="system", content=nudge_system_prompt(task, tone, context, language)),
            Message(role="user", content=user),
        ]
        reply = await self._call(messages, max_tokens=120)
        data = parse_json_object(reply)
        message = str(data.get("message", "")).strip()
        if not message:
            raise AIError("The model returned an empty nudge.")
        return Nudge(message=message[:200])
