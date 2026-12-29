"""Monitor engine: the periodic check loop, independent of Qt.

The engine takes injectable functions for capture, AI, enforcement and
notification, so it can be tested without Windows or a real model.
"""

from __future__ import annotations

import asyncio
import logging
import random
import threading
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Callable

from ..ai.adapter import AIEngine
from ..ai.runtime import AIError
from ..win.capture import Screenshot
from ..win.window import ActiveWindow, is_screen_locked
from .history import History
from .models import AppConfig, Classification
from .rules import classify_by_rules
from .scheduler import credit_cap, next_delay
from .secrets import SecretStore
from .state import StudyState

if TYPE_CHECKING:
    from .db import ContextDB

log = logging.getLogger(__name__)

FALLBACK_NUDGES = [
    "Eyes back on your task. The distraction can wait.",
    "You are off track. Close it and return to your work.",
    "Notice the pull, then come back to your task.",
    "That is a distraction. Finish your next study block first.",
]


@dataclass
class ScanResult:
    ok: bool
    classification: Classification | None = None
    error: str | None = None
    window: ActiveWindow | None = None


class MonitorEngine:
    def __init__(
        self,
        config_getter: Callable[[], AppConfig],
        state: StudyState,
        history: History,
        secrets: SecretStore,
        *,
        capture_fn: Callable[[ActiveWindow], Screenshot | None],
        window_fn: Callable[[], ActiveWindow],
        enforce_fn: Callable[[int, int, str, str, bool], str],
        notify_fn: Callable[[str, str, bool], None],
        locked_fn: Callable[[], bool] = is_screen_locked,
        ai: AIEngine | None = None,
        knowledge: "ContextDB | None" = None,
        rng: random.Random | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._config = config_getter
        self.state = state
        self.history = history
        self.secrets = secrets
        self.knowledge = knowledge
        self._capture = capture_fn
        self._window = window_fn
        self._enforce = enforce_fn
        self._notify = notify_fn
        self._locked = locked_fn
        self.ai = ai or AIEngine()
        self._rng = rng or random.Random()
        self._clock = clock
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread: threading.Thread | None = None

        self.next_check_ts: float | None = None
        self.last_error: str | None = None
        self.last_scan_ok: bool | None = None
        self.current_window: ActiveWindow | None = None
        self._last_nudge: dict[str, float] = {}
        self._last_enforced: dict[str, tuple[float, str]] = {}
        self._follow_up = False
        self._active_lock = threading.Lock()  # one AI/classify call at a time

    # ------------------------------------------------------------------ thread
    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="FocusGateMonitor", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread:
            self._thread.join(timeout=5.0)
            self._thread = None

    def request_check_soon(self) -> None:
        self._wake.set()

    def _run(self) -> None:
        while not self._stop.is_set():
            delay = self._step()
            self._wake.wait(timeout=max(0.2, delay))
            self._wake.clear()

    def _delay(self) -> float:
        rules = self._config().rules
        if self._follow_up:
            self._follow_up = False
            return 1.5
        return next_delay(rules.interval_min_s, rules.interval_max_s, self._rng)

    def _step(self) -> float:
        """One loop iteration. Returns the delay before the next one."""
        now = self._clock()
        with self._lock:
            events = self.state.refresh(now)
            self._log_events(events, now)
            if not self.state.monitoring_active(now):
                self.next_check_ts = None
                return 0.5
            if self._locked():
                # Do not count locked time: reset the gap anchor.
                if self.state.data.last_check_ts is not None:
                    self.state.data.last_check_ts = None
                self.next_check_ts = now + 1.0
                return 1.0

        if not self._active_lock.acquire(blocking=False):
            return 0.5
        try:
            self._check_once()
        except Exception:
            log.exception("Monitor check failed")
            self.last_error = "Unexpected monitor error"
        finally:
            self._active_lock.release()
        delay = self._delay()
        with self._lock:
            self.next_check_ts = self._clock() + delay
        return delay

    # ------------------------------------------------------------------ one check
    def _check_once(self) -> None:
        cfg = self._config()
        rules = cfg.rules
        win = self._window()
        with self._lock:
            self.current_window = win
            now = self._clock()

        knowledge = self.knowledge
        try:
            learned = knowledge.learned_rules() if knowledge is not None else None
            context = knowledge.context_text() if knowledge is not None else ""
        except Exception:
            log.exception("Could not read the context database")
            learned, context = None, ""

        verdict = classify_by_rules(
            win.exe, win.title,
            allowed_apps=rules.allowed_apps, blocked=rules.blocked, learned=learned,
        )
        if verdict is not None:
            self._apply(now, win, verdict, credit=True)
            return

        # Need the AI for everything else.
        screenshot = self._capture(win)
        if screenshot is not None and screenshot.is_black:
            with self._lock:
                self.state.record_check(
                    now, on_task=True, confidence=0.0, category="unknown",
                    evidence="Screen is blank or protected; skipped", source="rules",
                    app=win.exe or "unknown", credit=False,
                )
                self.last_scan_ok = True
                self.last_error = None
            return

        api_key = self.secrets.get_api_key()
        task = cfg.task_description or "Studying / doing homework"
        loop = asyncio.new_event_loop()
        try:
            result = loop.run_until_complete(
                self.ai.classify(
                    cfg.provider, api_key,
                    jpeg=screenshot.jpeg if screenshot else None,
                    exe=win.exe, title=win.title, task=task,
                    allowed=rules.allowed_apps, blocked=rules.blocked,
                    context=context,
                )
            )
        except AIError as exc:
            with self._lock:
                self.last_error = str(exc)
                self.last_scan_ok = False
                verdict = classify_by_rules(
                    win.exe, win.title,
                    allowed_apps=rules.allowed_apps, blocked=rules.blocked,
                    learned=learned,
                    use_fallback_keywords=True,
                    fallback_keywords=rules.fallback_keywords,
                )
            if verdict is not None:
                self._apply(now, win, verdict, credit=verdict["on_task"])
            return
        except Exception as exc:
            with self._lock:
                self.last_error = f"{type(exc).__name__}: {exc}"[:300]
                self.last_scan_ok = False
            return
        finally:
            loop.close()

        with self._lock:
            self.last_error = None
            self.last_scan_ok = True
        self._apply(now, win, result.model_dump(), credit=True)

    # ------------------------------------------------------------------ acting
    def _apply(self, now: float, win: ActiveWindow, verdict: dict, credit: bool) -> None:
        cfg = self._config()
        rules = cfg.rules
        on_task = bool(verdict["on_task"])
        with self._lock:
            events = self.state.record_check(
                now, on_task=on_task, confidence=float(verdict.get("confidence", 0.0)),
                category=str(verdict.get("category", "unknown")),
                evidence=str(verdict.get("evidence", "")),
                source=str(verdict.get("source", "vision")),
                app=win.exe or "unknown", credit=credit,
            )
            self._log_events(events, now)
            pending = self.state.data.goal_met_pending_confirm
        if self.knowledge is not None:
            try:
                self.knowledge.add_check(
                    now, win.exe or "unknown", str(verdict.get("category", "unknown")),
                    on_task, float(verdict.get("confidence", 0.0)), str(verdict.get("source", "vision")),
                )
            except Exception:
                log.exception("Could not record a check in the context database")

        if pending:
            self.history.add("goal_met", app=win.exe or "unknown")
            self._notify(
                "Study goal reached",
                "Open FocusGate and press \"I finished my task\" to start your break.",
                True,
            )
            return
        if on_task:
            return

        app = win.exe or (win.title or "unknown app")[:40]
        now2 = self._clock()
        exe_key = (win.exe or "").lower()
        last = self._last_enforced.get(exe_key)
        # Act on the same app at most once per cooldown window.
        if last is None or now2 - last >= rules.nudge_cooldown_s:
            outcome = self._enforce(win.hwnd, win.pid, win.exe, rules.action, rules.strict_mode)
            action = outcome or "none"
            self._last_enforced[exe_key] = now2
            if outcome in ("closed", "killed", "minimized"):
                self._follow_up = True
        else:
            action = "cooldown"

        nudge = self._pick_nudge(cfg)
        last_nudge = self._last_nudge.get(win.exe.lower(), 0.0)
        notified = False
        if now2 - last_nudge >= rules.nudge_cooldown_s:
            self._last_nudge[win.exe.lower()] = now2
            self._notify("Back to work", nudge, rules.show_overlay)
            notified = True
        with self._lock:
            self.state.note_distraction_handled(app, action, nudge)
        self.history.add(
            "nudge", app=app, category=str(verdict.get("category", "distraction")),
            reason=str(verdict.get("evidence", ""))[:200], action=action,
            nudge=nudge, notified=notified, source=str(verdict.get("source", "")),
        )

    def _pick_nudge(self, cfg: AppConfig) -> str:
        rules = cfg.rules
        if rules.custom_nudges:
            return self._rng.choice(rules.custom_nudges)
        app = ""
        with self._lock:
            if self.state.data.last_result:
                app = str(self.state.data.last_result.get("app", ""))
        try:
            loop = asyncio.new_event_loop()
            try:
                knowledge = self.knowledge
                tone = knowledge.tone() if knowledge is not None else ""
                context = knowledge.context_text() if knowledge is not None else ""
                message = loop.run_until_complete(
                    self.ai.nudge(
                        cfg.provider, self.secrets.get_api_key(),
                        app=app, task=cfg.task_description or "Studying / doing homework",
                        tone=tone, context=context,
                    )
                )
            finally:
                loop.close()
            if message.strip():
                return message.strip()[:200]
        except Exception as exc:
            log.info("AI nudge failed, using fallback: %s", exc)
        return self._rng.choice(FALLBACK_NUDGES)

    # ------------------------------------------------------------------ events
    def _log_events(self, events: list[str], now: float) -> None:
        for event in events or []:
            if event == "pause_ended":
                self.history.add("resume_auto")
            elif event == "unlock_ended":
                self.history.add("reward_ended")
            elif event == "unlock_goal":
                self.history.add("reward_started", reason="goal", minutes=self._config().rules.reward_minutes)
            elif event == "unlock_proof":
                self.history.add("reward_started", reason="proof", minutes=self._config().rules.reward_minutes)

    # ------------------------------------------------------------------ ui actions
    def user_pause(self, minutes: int, reason: str) -> None:
        with self._lock:
            now = self._clock()
            events = self.state.pause(now, minutes, reason)
            self.history.add("pause", minutes=minutes, reason=reason.strip())
            self._log_events(events, now)

    def user_resume(self) -> None:
        with self._lock:
            now = self._clock()
            events = self.state.resume(now)
            if events:
                self.history.add("resume")
            self._log_events(events, now)
            self._wake.set()

    def user_lock_now(self) -> None:
        with self._lock:
            now = self._clock()
            events = self.state.lock_now(now)
            if events:
                self.history.add("locked")
            self._log_events(events, now)
            self._wake.set()

    def user_confirm_finished(self, note: str, proof_name: str | None = None) -> None:
        with self._lock:
            now = self._clock()
            events = self.state.confirm_finished(now, note, has_proof=bool(proof_name))
            self.history.add("proof", note=note.strip()[:300], file=proof_name)
            self._log_events(events, now)
            self._wake.set()

    def snapshot(self) -> dict:
        with self._lock:
            now = self._clock()
            snap = self.state.snapshot(now)
            snap["next_check_in_s"] = (
                max(0.0, self.next_check_ts - now) if self.next_check_ts is not None and self.state.monitoring_active(now) else None
            )
            snap["last_error"] = self.last_error
            snap["last_scan_ok"] = self.last_scan_ok
            snap["current_app"] = self.current_window.exe if self.current_window else ""
            snap["current_title"] = self.current_window.title if self.current_window else ""
            snap["monitoring_active"] = self.state.monitoring_active(now)
            return snap
