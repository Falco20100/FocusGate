"""Typed settings and results for FocusGate."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

InputMode = Literal["auto", "vision", "ocr", "title"]
ActionType = Literal["close", "minimize"]
Category = Literal["study", "neutral", "distraction", "unknown"]

DEFAULT_FALLBACK_KEYWORDS = [
    "youtube",
    "tiktok",
    "instagram",
    "reddit",
    "netflix",
    "twitch",
    "twitter",
    "facebook",
    "9gag",
    "steam",
    "disney+",
    "prime video",
    "hulu",
]


class ProviderPreset(BaseModel):
    key: str
    label: str
    base_url: str
    model_placeholder: str
    needs_key: bool
    is_local: bool
    litellm_prefix: str = ""  # "" = use model name as typed
    openai_compatible: bool = False  # prefix with "openai/" and send api_base


PRESETS: dict[str, ProviderPreset] = {
    "ollama": ProviderPreset(
        key="ollama", label="Ollama (local)", base_url="http://127.0.0.1:11434",
        model_placeholder="llama3.2 or qwen2.5vl:7b", needs_key=False, is_local=True,
        litellm_prefix="ollama_chat/",
    ),
    "llamacpp": ProviderPreset(
        key="llamacpp", label="llama.cpp server (local)", base_url="http://127.0.0.1:8080/v1",
        model_placeholder="local-model", needs_key=False, is_local=True, openai_compatible=True,
    ),
    "lmstudio": ProviderPreset(
        key="lmstudio", label="LM Studio (local)", base_url="http://127.0.0.1:1234/v1",
        model_placeholder="local-model", needs_key=False, is_local=True, openai_compatible=True,
    ),
    "openai": ProviderPreset(
        key="openai", label="OpenAI", base_url="",
        model_placeholder="gpt-4o-mini", needs_key=True, is_local=False,
    ),
    "anthropic": ProviderPreset(
        key="anthropic", label="Anthropic", base_url="",
        model_placeholder="claude-3-5-haiku-latest", needs_key=True, is_local=False,
        litellm_prefix="anthropic/",
    ),
    "gemini": ProviderPreset(
        key="gemini", label="Google Gemini", base_url="",
        model_placeholder="gemini-2.0-flash", needs_key=True, is_local=False,
        litellm_prefix="gemini/",
    ),
    "openrouter": ProviderPreset(
        key="openrouter", label="OpenRouter", base_url="",
        model_placeholder="openai/gpt-4o-mini", needs_key=True, is_local=False,
        litellm_prefix="openrouter/",
    ),
    "groq": ProviderPreset(
        key="groq", label="Groq", base_url="",
        model_placeholder="llama-3.3-70b-versatile", needs_key=True, is_local=False,
        litellm_prefix="groq/",
    ),
    "custom": ProviderPreset(
        key="custom", label="Custom (OpenAI-compatible)", base_url="http://127.0.0.1:8000/v1",
        model_placeholder="model-name", needs_key=False, is_local=False, openai_compatible=True,
    ),
}


class ProviderConfig(BaseModel):
    preset: str = "ollama"
    base_url: str = "http://127.0.0.1:11434"
    model: str = "llama3.2"
    input_mode: InputMode = "auto"
    timeout_s: int = 30

    @field_validator("preset")
    @classmethod
    def _known_preset(cls, value: str) -> str:
        if value not in PRESETS:
            raise ValueError(f"Unknown provider preset: {value}")
        return value

    @field_validator("timeout_s")
    @classmethod
    def _timeout_range(cls, value: int) -> int:
        return max(5, min(180, value))


class RulesConfig(BaseModel):
    interval_min_s: int = 5
    interval_max_s: int = 20
    allowed_apps: list[str] = Field(default_factory=list)
    blocked: list[str] = Field(default_factory=list)
    action: ActionType = "close"
    strict_mode: bool = False
    goal_minutes: int = 45
    reward_minutes: int = 20
    confidence_threshold: float = 0.6
    nudge_cooldown_s: int = 20
    custom_nudges: list[str] = Field(default_factory=list)
    show_overlay: bool = True
    fallback_keywords: list[str] = Field(default_factory=lambda: list(DEFAULT_FALLBACK_KEYWORDS))

    @field_validator("interval_min_s", "interval_max_s")
    @classmethod
    def _interval_range(cls, value: int) -> int:
        if value < 2 or value > 300:
            raise ValueError("Check interval must be between 2 and 300 seconds.")
        return value

    @model_validator(mode="after")
    def _max_ge_min(self) -> "RulesConfig":
        if self.interval_max_s < self.interval_min_s:
            raise ValueError("Max check interval must be greater than or equal to min interval.")
        return self

    @field_validator("goal_minutes")
    @classmethod
    def _goal_range(cls, value: int) -> int:
        if value < 5 or value > 480:
            raise ValueError("Study goal must be between 5 and 480 minutes.")
        return value

    @field_validator("reward_minutes")
    @classmethod
    def _reward_range(cls, value: int) -> int:
        if value < 5 or value > 120:
            raise ValueError("Reward duration must be between 5 and 120 minutes.")
        return value

    @field_validator("confidence_threshold")
    @classmethod
    def _confidence_range(cls, value: float) -> float:
        if value < 0.0 or value > 1.0:
            raise ValueError("Confidence threshold must be between 0 and 1.")
        return value

    @field_validator("nudge_cooldown_s")
    @classmethod
    def _cooldown_range(cls, value: int) -> int:
        if value < 0 or value > 600:
            raise ValueError("Nudge cooldown must be between 0 and 600 seconds.")
        return value

    @field_validator("blocked", "allowed_apps", "custom_nudges", "fallback_keywords")
    @classmethod
    def _clean_list(cls, value: list[str]) -> list[str]:
        seen: set[str] = set()
        out: list[str] = []
        for item in value:
            cleaned = " ".join(str(item).split()).strip()
            if cleaned and cleaned.lower() not in seen:
                seen.add(cleaned.lower())
                out.append(cleaned)
        return out


class SystemConfig(BaseModel):
    start_with_windows: bool = False


class AppConfig(BaseModel):
    provider: ProviderConfig = Field(default_factory=ProviderConfig)
    rules: RulesConfig = Field(default_factory=RulesConfig)
    system: SystemConfig = Field(default_factory=SystemConfig)
    task_description: str = "Studying / doing homework"
    onboarding_done: bool = False


class Classification(BaseModel):
    """Result of the tinyllm classify_state function."""

    on_task: bool
    confidence: float = Field(ge=0.0, le=1.0)
    category: Category
    evidence: str
    source: Literal["vision", "title", "ocr", "rules", "fallback"] = "vision"


class Nudge(BaseModel):
    """Result of the tinyllm generate_nudge function."""

    message: str
