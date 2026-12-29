"""Study state machine: verified time, goal, reward unlock, paused state.

Pure Python and clock-injected so it can be tested without Windows or Qt.
"""

from __future__ import annotations

import json
import os
import tempfile
from datetime import date
from enum import Enum
from pathlib import Path
from typing import Callable

from pydantic import BaseModel, Field

from .. import paths
from .models import RulesConfig
from .scheduler import credit_cap

PAUSE_CHOICES_MIN = (15, 30, 60)
MIN_PAUSE_REASON_CHARS = 10
MIN_NOTE_CHARS = 3


class State(str, Enum):
    MONITORING = "monitoring"
    STUDYING = "studying"
    UNLOCKED = "unlocked"
    PAUSED = "paused"


STATE_LABELS = {
    State.MONITORING: "Monitoring",
    State.STUDYING: "Studying",
    State.UNLOCKED: "Unlocked",
    State.PAUSED: "Paused",
}


class PersistedState(BaseModel):
    day: str = ""
    today_verified_seconds: float = 0.0
    today_nudges: int = 0
    goal_seconds: float = 0.0
    goal_met_pending_confirm: bool = False
    unlock_until: float | None = None
    unlock_reason: str | None = None
    pause_until: float | None = None
    pause_reason: str | None = None
    last_check_ts: float | None = None
    last_result: dict | None = None
    clean_shutdown: bool = True


class StudyState:
    def __init__(
        self,
        rules: Callable[[], RulesConfig] | None = None,
        path: Path | None = None,
        data: PersistedState | None = None,
    ) -> None:
        self._path = path or paths.state_path()
        self._rules = rules or (lambda: RulesConfig())
        self._save_hook: Callable[[PersistedState], None] | None = None
        self.data = data if data is not None else self._load()

    # ------------------------------------------------------------------ storage
    def _load(self) -> PersistedState:
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
            return PersistedState.model_validate(raw)
        except Exception:
            return PersistedState()

    def _save(self) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(prefix="state-", suffix=".tmp", dir=str(self._path.parent))
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(self.data.model_dump_json(indent=2))
            os.replace(tmp, self._path)
        except OSError:
            pass
        if self._save_hook is not None:
            self._save_hook(self.data)

    def reset(self) -> None:
        """Forget progress, timers, pause and unlock state (reset to defaults)."""
        self.data = PersistedState(day=date.today().isoformat())
        self._save()

    # ------------------------------------------------------------------ helpers
    def _roll_day(self, now: float) -> bool:
        today = date.fromtimestamp(now).isoformat()
        if self.data.day != today:
            self.data.day = today
            self.data.today_verified_seconds = 0.0
            self.data.today_nudges = 0
            return True
        return False

    def refresh(self, now: float) -> list[str]:
        """Apply timer expiries. Returns event names."""
        events: list[str] = []
        changed = self._roll_day(now)
        if self.data.pause_until is not None and now >= self.data.pause_until:
            self.data.pause_until = None
            self.data.pause_reason = None
            changed = True
            events.append("pause_ended")
        if self.data.unlock_until is not None and now >= self.data.unlock_until:
            self.data.unlock_until = None
            self.data.unlock_reason = None
            self.data.goal_seconds = 0.0
            self.data.goal_met_pending_confirm = False
            self.data.last_check_ts = None
            changed = True
            events.append("unlock_ended")
        if changed:
            self._save()
        return events

    def state(self, now: float) -> State:
        self.refresh(now)
        if self.data.pause_until is not None:
            return State.PAUSED
        if self.data.unlock_until is not None:
            return State.UNLOCKED
        if self.data.goal_seconds > 0 or self.data.goal_met_pending_confirm:
            return State.STUDYING
        return State.MONITORING

    def monitoring_active(self, now: float) -> bool:
        """True when the monitor should take checks and count time."""
        if self.state(now) not in (State.MONITORING, State.STUDYING):
            return False
        return not self.data.goal_met_pending_confirm

    # ------------------------------------------------------------------ actions
    def record_check(
        self,
        now: float,
        *,
        on_task: bool,
        confidence: float,
        category: str,
        evidence: str,
        source: str,
        app: str,
        credit: bool = True,
        observed: str = "",
        sure: bool = True,
    ) -> list[str]:
        """Record one classification. Returns event names (e.g. goal_reached)."""
        events = self.refresh(now)
        rules = self._rules()
        if self.data.pause_until is not None or self.data.unlock_until is not None:
            return events
        if self.data.goal_met_pending_confirm:
            return events

        prev = self.data.last_check_ts
        self.data.last_check_ts = now
        if on_task and confidence >= rules.confidence_threshold and credit and prev is not None:
            elapsed = now - prev
            cap = credit_cap(rules.interval_min_s, rules.interval_max_s)
            if 0 < elapsed <= cap:
                goal_seconds = rules.goal_minutes * 60.0
                add = min(elapsed, max(0.0, goal_seconds - self.data.goal_seconds))
                self.data.goal_seconds += add
                self.data.today_verified_seconds += add
                if self.data.goal_seconds >= goal_seconds - 1e-6:
                    self.data.goal_seconds = goal_seconds
                    self.data.goal_met_pending_confirm = True
                    events.append("goal_reached")

        self.data.last_result = {
            "ts": now,
            "on_task": bool(on_task),
            "confidence": float(confidence),
            "category": category,
            "evidence": str(evidence)[:200],
            "source": source,
            "app": app,
            "observed": str(observed)[:200],
            "sure": bool(sure),
        }
        self._save()
        return events

    def note_distraction_handled(self, app: str, action: str, nudge: str) -> None:
        self.data.today_nudges += 1
        if self.data.last_result is not None:
            self.data.last_result["action"] = action
            self.data.last_result["nudge"] = nudge
        self._save()

    def confirm_finished(self, now: float, note: str, has_proof: bool = False) -> list[str]:
        """The 'I finished my task' confirmation. Starts the reward timer."""
        note = (note or "").strip()
        if len(note) < MIN_NOTE_CHARS:
            raise ValueError("Write a short note about what you finished.")
        self.refresh(now)
        rules = self._rules()
        goal_seconds = rules.goal_minutes * 60.0
        reached_goal = self.data.goal_seconds >= goal_seconds - 1e-6
        reason = "goal" if reached_goal else "proof"
        self.data.unlock_until = now + rules.reward_minutes * 60.0
        self.data.unlock_reason = reason
        self.data.goal_seconds = 0.0
        self.data.goal_met_pending_confirm = False
        self.data.last_check_ts = None
        self._save()
        return [f"unlock_{reason}"]

    def pause(self, now: float, minutes: int, reason: str) -> list[str]:
        if minutes not in PAUSE_CHOICES_MIN:
            raise ValueError("Pause must be 15, 30 or 60 minutes.")
        reason = " ".join((reason or "").split())
        if len(reason) < MIN_PAUSE_REASON_CHARS:
            raise ValueError(f"Type a short reason (at least {MIN_PAUSE_REASON_CHARS} characters).")
        self.refresh(now)
        self.data.pause_until = now + minutes * 60.0
        self.data.pause_reason = reason
        self._save()
        return ["pause_started"]

    def resume(self, now: float) -> list[str]:
        self.refresh(now)
        if self.data.pause_until is None:
            return []
        self.data.pause_until = None
        self.data.pause_reason = None
        self.data.last_check_ts = None
        self._save()
        return ["resumed"]

    def lock_now(self, now: float) -> list[str]:
        """End a reward break early and go back to work with a fresh goal."""
        self.refresh(now)
        if self.data.unlock_until is None:
            return []
        self.data.unlock_until = None
        self.data.unlock_reason = None
        self.data.goal_seconds = 0.0
        self.data.goal_met_pending_confirm = False
        self.data.last_check_ts = None
        self._save()
        return ["locked"]

    # ------------------------------------------------------------------ session markers
    def mark_running(self) -> None:
        """Remember that a session is active (used to spot unclean exits)."""
        self.data.clean_shutdown = False
        self._save()

    def mark_clean(self) -> None:
        self.data.clean_shutdown = True
        self._save()

    # ------------------------------------------------------------------ view
    def snapshot(self, now: float) -> dict:
        st = self.state(now)
        rules = self._rules()
        goal_seconds = float(rules.goal_minutes * 60)
        unlock_remaining = max(0.0, (self.data.unlock_until or 0.0) - now) if self.data.unlock_until else 0.0
        pause_remaining = max(0.0, (self.data.pause_until or 0.0) - now) if self.data.pause_until else 0.0
        return {
            "state": st.value,
            "label": STATE_LABELS[st],
            "goal_seconds": float(self.data.goal_seconds),
            "goal_target_seconds": goal_seconds,
            "progress": max(0.0, min(1.0, self.data.goal_seconds / goal_seconds)) if goal_seconds else 0.0,
            "today_verified_seconds": float(self.data.today_verified_seconds),
            "today_nudges": int(self.data.today_nudges),
            "goal_met_pending_confirm": bool(self.data.goal_met_pending_confirm),
            "unlock_remaining_s": unlock_remaining,
            "unlock_reason": self.data.unlock_reason,
            "pause_remaining_s": pause_remaining,
            "pause_reason": self.data.pause_reason,
            "last_result": self.data.last_result,
        }
