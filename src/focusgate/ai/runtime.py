"""tinyllm runtime configuration: generated tinyllm.yaml, env vars and model names.

This is the only module that maps FocusGate provider settings onto tinyllm /
LiteLLM settings. No other app code knows how a provider is addressed.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from .. import paths
from ..core.models import PRESETS, ProviderConfig


class AIError(RuntimeError):
    """Provider call failed (network, bad key, bad output)."""


class VisionUnsupported(AIError):
    """The selected model or provider cannot take an image."""


KEY_ENV = {
    "openai": "OPENAI_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
    "gemini": "GEMINI_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
    "groq": "GROQ_API_KEY",
}

# Model-name hints for "Auto" input mode. Vision models are tried with the
# screenshot; text-only models use OCR or the window title.
_VISION_HINTS = (
    "vl", "vision", "llava", "gpt-4o", "gpt-4.1", "gpt-4.5", "gpt-5", "chatgpt-4o",
    "claude-3", "claude-4", "claude-sonnet", "claude-opus", "claude-haiku",
    "gemini", "pixtral", "minicpm-v", "moondream", "gemma3", "gemma-3", "internvl",
    "qwen2-vl", "qwen2.5-vl", "qwen3-vl", "llama4", "llama-4", "mistral-small3",
)


def looks_multimodal(model: str) -> bool:
    lowered = (model or "").lower()
    return any(hint in lowered for hint in _VISION_HINTS)


def resolve_model(provider: ProviderConfig) -> str:
    """Turn the provider settings into the LiteLLM model string tinyllm uses."""
    model = (provider.model or "").strip()
    if not model:
        raise AIError("Model name is empty. Set a model in AI Provider settings.")
    preset = PRESETS[provider.preset]
    if preset.openai_compatible:
        return model if model.startswith("openai/") else f"openai/{model}"
    prefix = preset.litellm_prefix
    if not prefix:
        return model
    if model.startswith(prefix):
        return model
    if preset.key == "ollama" and (model.startswith("ollama/") or model.startswith("ollama_chat/")):
        return model
    if preset.key == "openrouter" and model.startswith("openrouter/"):
        return model
    return prefix + model


def _base_url(provider: ProviderConfig) -> str:
    base = (provider.base_url or "").strip() or PRESETS[provider.preset].base_url
    return base.rstrip("/")


def apply_env(provider: ProviderConfig, api_key: str) -> None:
    """Push provider URL/key into the env vars tinyllm/LiteLLM read."""
    preset = PRESETS[provider.preset]
    api_key = (api_key or "").strip()
    if preset.key == "ollama":
        os.environ["OLLAMA_API_BASE"] = _base_url(provider)
    elif preset.openai_compatible:
        base = _base_url(provider)
        os.environ["OPENAI_API_BASE"] = base
        os.environ["OPENAI_BASE_URL"] = base
        os.environ["OPENAI_API_KEY"] = api_key or "sk-not-needed"
    else:
        os.environ[KEY_ENV[preset.key]] = api_key
        if preset.key == "openai" and (provider.base_url or "").strip():
            base = _base_url(provider)
            os.environ["OPENAI_API_BASE"] = base
            os.environ["OPENAI_BASE_URL"] = base


def _configure_tiktoken_cache() -> None:
    """Point tiktoken at the bundled encoding files so it works offline."""
    if os.environ.get("TIKTOKEN_CACHE_DIR"):
        return
    candidates: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "tiktoken_cache")
    candidates.append(Path(__file__).resolve().parents[3] / "packaging" / "tiktoken_cache")
    for candidate in candidates:
        if candidate.is_dir() and any(candidate.iterdir()):
            os.environ["TIKTOKEN_CACHE_DIR"] = str(candidate)
            return


def write_tinyllm_config() -> Path:
    """Write runtime/tinyllm.yaml (no secrets inside) and point tinyllm at it."""
    _configure_tiktoken_cache()
    # Never let a stray Langfuse configuration turn on tracing.
    for var in ("LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY", "LANGFUSE_HOST"):
        os.environ.pop(var, None)
    target = paths.runtime_dir() / f"tinyllm-{os.getpid()}.yaml"
    target.write_text(
        "LOGS:\n"
        "  LOGGING: false\n"
        "  LOG_STATES: []\n"
        "LLM_PROVIDERS:\n"
        "  OPENAI_API_KEY: ''\n"
        "  ANTHROPIC_API_KEY: ''\n"
        "  GEMINI_API_KEY: ''\n"
        "  OPENROUTER_API_KEY: ''\n"
        "  GROQ_API_KEY: ''\n"
        "LANGFUSE:\n"
        "  PROJECT_ID: ''\n"
        "  PUBLIC_KEY: ''\n"
        "  SECRET_KEY: ''\n"
        "  HOST: 'https://cloud.langfuse.com'\n"
        "POSTGRES:\n"
        "  USERNAME: ''\n"
        "  PASSWORD: ''\n"
        "  HOST: ''\n"
        "  PORT: ''\n"
        "  NAME: ''\n",
        encoding="utf-8",
    )
    try:
        os.chmod(target, 0o600)
    except OSError:
        pass
    os.environ["TINYLLM_CONFIG_PATH"] = str(target)
    return target


def ensure_tinyllm_config() -> None:
    """Write the runtime config if this process does not have one yet."""
    current = os.environ.get("TINYLLM_CONFIG_PATH", "")
    if current and os.path.isfile(current):
        return
    write_tinyllm_config()


def cleanup_runtime_config() -> None:
    """Delete this process's tinyllm.yaml. Call on exit."""
    target = os.environ.get("TINYLLM_CONFIG_PATH", "")
    runtime = str(paths.runtime_dir())
    if target and os.path.dirname(os.path.abspath(target)) == os.path.abspath(runtime):
        try:
            os.unlink(target)
        except OSError:
            pass
