"""High-level AI entry points: choose the input mode and call tinyllm."""

from __future__ import annotations

import time
from typing import Callable

from ..core.models import Classification, ProviderConfig
from . import runtime
from .functions import FocusAI
from .runtime import AIError, VisionUnsupported


def _default_ocr(jpeg: bytes) -> str:
    try:
        from ..win.ocr import ocr_jpeg

        return ocr_jpeg(jpeg)
    except Exception:
        return ""


def _ocr_ready() -> bool:
    try:
        from ..win.ocr import ocr_available

        return ocr_available()
    except Exception:
        return False


class AIEngine:
    """Stateless wrapper around FocusAI with input-mode selection.

    Mode order when a mode is not available or the model rejects an image:
        vision -> ocr -> title
    """

    def __init__(self, ocr_fn: Callable[[bytes], str] | None = None) -> None:
        self._ocr = ocr_fn or _default_ocr
        self._downgraded: dict[tuple[str, str], str] = {}

    # ------------------------------------------------------------------ modes
    @staticmethod
    def _key(provider: ProviderConfig) -> tuple[str, str]:
        return provider.preset, (provider.model or "").strip().lower()

    def effective_mode(self, provider: ProviderConfig) -> str:
        if provider.input_mode != "auto":
            return provider.input_mode
        remembered = self._downgraded.get(self._key(provider))
        if remembered:
            return remembered
        if runtime.looks_multimodal(provider.model):
            return "vision"
        return "ocr" if _ocr_ready() else "title"

    def _candidates(self, mode: str) -> list[str]:
        if mode == "vision":
            return ["vision", "ocr", "title"]
        if mode == "ocr":
            return ["ocr", "title"]
        return [mode]

    # ------------------------------------------------------------------ classify
    async def classify(
        self,
        provider: ProviderConfig,
        api_key: str,
        *,
        jpeg: bytes | None,
        exe: str,
        title: str,
        task: str,
        allowed: list[str],
        blocked: list[str],
        context: str = "",
        site: str = "",
        fallback_provider: ProviderConfig | None = None,
        fallback_key: str = "",
    ) -> Classification:
        result = await self._classify_once(
            provider, api_key, jpeg=jpeg, exe=exe, title=title, task=task, allowed=allowed,
            blocked=blocked, context=context, site=site,
        )
        # Second look: the first model said it is not sure. Ask the fallback model once.
        if result.sure is False and fallback_provider is not None:
            try:
                second = await self._classify_once(
                    fallback_provider, fallback_key, jpeg=jpeg, exe=exe, title=title, task=task,
                    allowed=allowed, blocked=blocked, context=context, site=site,
                )
                if second.sure:
                    return second
            except Exception:
                pass
        return result

    async def _classify_once(
        self,
        provider: ProviderConfig,
        api_key: str,
        *,
        jpeg: bytes | None,
        exe: str,
        title: str,
        task: str,
        allowed: list[str],
        blocked: list[str],
        context: str = "",
        site: str = "",
    ) -> Classification:
        ai = FocusAI(provider, api_key)
        starting_mode = self.effective_mode(provider)
        last_error: Exception | None = None
        ocr_cache: list[str | None] = [None]

        def ocr_text() -> str:
            if ocr_cache[0] is None:
                ocr_cache[0] = self._ocr(jpeg) if jpeg else ""
            return ocr_cache[0] or ""

        for mode in self._candidates(starting_mode):
            try:
                if mode == "vision":
                    if not jpeg:
                        raise VisionUnsupported("No screenshot available.")
                    return await ai.classify_vision(
                        jpeg, exe, title, task, allowed, blocked, context=context, site=site
                    )
                if mode == "ocr":
                    text = ocr_text()
                    if not text.strip():
                        last_error = AIError("OCR found no text on screen.")
                        continue
                    result = await ai.classify_text(
                        exe, title, task, allowed, blocked, ocr_text=text, source="ocr",
                        context=context, site=site,
                    )
                else:
                    result = await ai.classify_text(
                        exe, title, task, allowed, blocked, ocr_text="", source="title",
                        context=context, site=site,
                    )
                if mode != starting_mode and provider.input_mode == "auto":
                    self._downgraded[self._key(provider)] = mode
                return result
            except VisionUnsupported as exc:
                last_error = exc
                continue
            except AIError as exc:
                last_error = exc
                break
        if last_error is None:
            last_error = AIError("Classification failed.")
        raise AIError(str(last_error)) from last_error

    # ------------------------------------------------------------------ nudge
    async def nudge(
        self, provider: ProviderConfig, api_key: str, *, app: str, task: str,
        tone: str = "", context: str = "", language: str = "English",
    ) -> str:
        ai = FocusAI(provider, api_key)
        try:
            result = await ai.nudge(app, task, tone=tone, context=context, language=language)
        except TypeError:
            # A patched or fake AI object may not accept the language argument.
            result = await ai.nudge(app, task, tone=tone, context=context)
        return result.message

    # ------------------------------------------------------------------ test
    async def test_connection(self, provider: ProviderConfig, api_key: str) -> dict:
        """One-shot text call. Works for every provider and needs no screenshot."""
        started = time.perf_counter()
        ai = FocusAI(provider, api_key)
        sample = await ai.classify_text(
            "chrome.exe",
            "Introduction to Calculus - Lecture 3 - YouTube",
            "Studying calculus",
            [],
            [],
            ocr_text="",
            source="title",
        )
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        return {
            "ok": True,
            "latency_ms": elapsed_ms,
            "model": runtime.resolve_model(provider),
            "mode": self.effective_mode(provider),
            "sample": sample.model_dump(),
        }
