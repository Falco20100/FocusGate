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
    "dashscope": ProviderPreset(
        key="dashscope", label="Qwen / Alibaba DashScope",
        base_url="https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
        model_placeholder="qwen-plus", needs_key=True, is_local=False, openai_compatible=True,
    ),
    "custom": ProviderPreset(
        key="custom", label="Custom (OpenAI-compatible)", base_url="http://127.0.0.1:8000/v1",
        model_placeholder="model-name", needs_key=False, is_local=False, openai_compatible=True,
    ),
}


def _parse_hhmm(text: str) -> int:
    """'08:30' -> minutes since midnight. Raises ValueError on bad input."""
    value = str(text or "").strip()
    parts = value.split(":")
    if len(parts) != 2 or not parts[0].isdigit() or not parts[1].isdigit():
        raise ValueError(f"Time '{value}' must look like HH:MM, for example 08:00.")
    hour, minute = int(parts[0]), int(parts[1])
    if hour > 23 or minute > 59:
        raise ValueError(f"Time '{value}' is not a valid time of day.")
    return hour * 60 + minute


def parse_budgets(entries: list[str]) -> dict[str, int]:
    """Parse ['steam.exe=30', ...] into {'steam.exe': 30}. Raises ValueError."""
    budgets: dict[str, int] = {}
    for raw in entries or []:
        text = str(raw).strip()
        if not text:
            continue
        if "=" not in text:
            raise ValueError(f"Budget '{text}' must look like app=minutes per day, for example steam.exe=30.")
        app, _, mins = text.partition("=")
        name = app.strip().lower()
        try:
            minutes = int(mins.strip())
        except ValueError as exc:
            raise ValueError(f"Budget '{text}' needs a whole number of minutes after '='.") from exc
        if not name:
            raise ValueError(f"Budget '{text}' has no app name.")
        if minutes < 1 or minutes > 720:
            raise ValueError(f"Budget for {name} must be between 1 and 720 minutes per day.")
        budgets[name] = minutes
    return budgets


class ProviderConfig(BaseModel):
    preset: str = "ollama"
    base_url: str = "http://127.0.0.1:11434"
    model: str = "llama3.2"
    input_mode: InputMode = "auto"
    timeout_s: int = 30
    # Optional second-opinion model, asked only when the first model is not sure.
    fallback_enabled: bool = False
    fallback_preset: str = "dashscope"
    fallback_base_url: str = ""
    fallback_model: str = ""

    @field_validator("preset", "fallback_preset")
    @classmethod
    def _known_preset(cls, value: str) -> str:
        if value not in PRESETS:
            raise ValueError(f"Unknown provider preset: {value}")
        return value

    def fallback_provider(self) -> "ProviderConfig | None":
        """Provider to ask when the first model says it is not sure."""
        if not self.fallback_enabled or not (self.fallback_model or "").strip():
            return None
        preset = PRESETS[self.fallback_preset]
        return ProviderConfig(
            preset=self.fallback_preset,
            base_url=(self.fallback_base_url or "").strip() or preset.base_url,
            model=self.fallback_model.strip(),
            input_mode="auto",
            timeout_s=self.timeout_s,
        )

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
    close_warning_s: int = 10
    ai_cache_minutes: int = 10
    budgets: list[str] = Field(default_factory=list)
    schedule_enabled: bool = False
    schedule_start: str = "08:00"
    schedule_end: str = "22:00"
    schedule_days: str = ""  # "mon-fri" or "mon,tue"; empty = every day
    schedule_blocks: str = ""  # "16:00-19:00, 20:00-22:00"; empty = start-end
    exam_mode_until: str = ""  # YYYY-MM-DD; stricter and faster checks until this date
    # Site rules (domains or URL parts), used by the extension and the monitor.
    blocked_sites: list[str] = Field(default_factory=list)
    allowed_sites: list[str] = Field(default_factory=list)
    # Private apps and sites: never screenshotted and never sent to the AI.
    private_apps: list[str] = Field(default_factory=list)
    private_sites: list[str] = Field(default_factory=list)
    # Adaptive timing: longer gaps on a long on-task streak, shorter after a nudge.
    adaptive_timing: bool = True
    # Friction ladder: nudge first, close second, then a cooling-off block.
    friction_enabled: bool = False
    friction_nudge_first: bool = True
    friction_strikes: int = 3
    friction_cooldown_min: int = 10
    friction_window_min: int = 60
    # Trust guard: many past on-task overrides make the AI stricter for that app.
    trust_enabled: bool = True
    nudge_language: str = "English"
    weekly_goal_minutes: int = 0

    @field_validator("friction_strikes")
    @classmethod
    def _friction_strikes(cls, value: int) -> int:
        if value < 2 or value > 10:
            raise ValueError("Friction cooling-off strike must be between 2 and 10.")
        return value

    @field_validator("friction_cooldown_min")
    @classmethod
    def _friction_cooldown(cls, value: int) -> int:
        if value < 1 or value > 120:
            raise ValueError("Cooling-off block must be between 1 and 120 minutes.")
        return value

    @field_validator("friction_window_min")
    @classmethod
    def _friction_window(cls, value: int) -> int:
        if value < 5 or value > 480:
            raise ValueError("Friction window must be between 5 and 480 minutes.")
        return value

    @field_validator("weekly_goal_minutes")
    @classmethod
    def _weekly_goal(cls, value: int) -> int:
        if value < 0 or value > 3360:
            raise ValueError("Weekly goal must be between 0 and 3360 minutes.")
        return value

    @field_validator("nudge_language")
    @classmethod
    def _language(cls, value: str) -> str:
        cleaned = " ".join(str(value or "").split())[:40]
        return cleaned or "English"

    @field_validator("schedule_days")
    @classmethod
    def _days(cls, value: str) -> str:
        from .scheduler import format_days, parse_days

        return format_days(parse_days(value))

    @field_validator("schedule_blocks")
    @classmethod
    def _blocks(cls, value: str) -> str:
        from .scheduler import parse_blocks

        blocks = parse_blocks(value)
        return ", ".join(
            f"{a // 60:02d}:{a % 60:02d}-{b // 60:02d}:{b % 60:02d}" for a, b in blocks
        )

    @field_validator("exam_mode_until")
    @classmethod
    def _exam_date(cls, value: str) -> str:
        from datetime import date as _date

        cleaned = str(value or "").strip()
        if not cleaned:
            return ""
        try:
            return _date.fromisoformat(cleaned).isoformat()
        except ValueError as exc:
            raise ValueError("Exam mode date must look like YYYY-MM-DD, for example 2026-06-30.") from exc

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

    @field_validator("close_warning_s")
    @classmethod
    def _warning_range(cls, value: int) -> int:
        if value < 0 or value > 60:
            raise ValueError("Close warning must be between 0 and 60 seconds.")
        return value

    @field_validator("ai_cache_minutes")
    @classmethod
    def _cache_range(cls, value: int) -> int:
        if value < 0 or value > 120:
            raise ValueError("AI cache time must be between 0 and 120 minutes.")
        return value

    @field_validator("budgets")
    @classmethod
    def _clean_budgets(cls, value: list[str]) -> list[str]:
        parsed = parse_budgets(value)
        return [f"{app}={minutes}" for app, minutes in parsed.items()]

    @field_validator("schedule_start", "schedule_end")
    @classmethod
    def _schedule_time(cls, value: str) -> str:
        minutes = _parse_hhmm(value)
        return f"{minutes // 60:02d}:{minutes % 60:02d}"

    @field_validator(
        "blocked", "allowed_apps", "custom_nudges", "fallback_keywords",
        "blocked_sites", "allowed_sites", "private_apps", "private_sites",
    )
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
    browser_bridge_enabled: bool = True
    browser_bridge_port: int = 8765
    lock_enabled: bool = False
    lock_hash: str = ""
    quit_protection: bool = True  # ask for the passphrase to quit during a locked session
    watchdog_enabled: bool = True  # restart FocusGate if it is stopped while locked

    @field_validator("browser_bridge_port")
    @classmethod
    def _port_range(cls, value: int) -> int:
        if value < 1024 or value > 65535:
            raise ValueError("Browser bridge port must be between 1024 and 65535.")
        return value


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
    source: Literal["vision", "title", "ocr", "rules", "fallback", "private"] = "vision"
    observed: str = ""
    sure: bool = True


class Nudge(BaseModel):
    """Result of the tinyllm generate_nudge function."""

    message: str
