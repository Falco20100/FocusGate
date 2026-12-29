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
from .models import AppConfig, Classification, parse_budgets
from .rules import BROWSER_EXES, classify_by_rules
from .scheduler import credit_cap, next_delay, within_schedule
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


@dataclass
class _PendingClose:
    """A distraction verdict waiting out the short warning before closing."""

    token: int
    win: ActiveWindow
    verdict: dict
    deadline: float
    timer: Any = None
    done: bool = False


def day_start_ts(now: float) -> float:
    """Local midnight for a timestamp (start of the budget day)."""
    from datetime import datetime

    dt = datetime.fromtimestamp(now)
    return datetime(dt.year, dt.month, dt.day).timestamp()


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
        prompt_fn: Callable[[dict], None] | None = None,
        tab_report_fn: Callable[[], dict | None] | None = None,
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
        self._prompt = prompt_fn
        self._tab_report = tab_report_fn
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
        self._pending: _PendingClose | None = None
        self._pending_seq = 0
        self._ai_cache: dict[tuple[str, str], tuple[float, dict]] = {}
        self._prev_check_ts: float | None = None
        self._last_site = ""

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
        with self._lock:
            pending = self._pending
            if pending is not None:
                pending.done = True
                self._pending = None
                if pending.timer is not None:
                    pending.timer.cancel()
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
            if not within_schedule(self._config().rules, now):
                self.next_check_ts = None
                return 15.0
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
    def _detect_site(self, win: ActiveWindow) -> str:
        """Active tab address from the browser extension, for browser windows only."""
        self._last_site = ""
        if self._tab_report is None or (win.exe or "").lower() not in BROWSER_EXES:
            return ""
        try:
            report = self._tab_report()
        except Exception:
            report = None
        if not report:
            return ""
        url = str(report.get("url", "") or "").strip()[:300]
        self._last_site = url
        return url

    def _check_once(self) -> None:
        cfg = self._config()
        rules = cfg.rules
        win = self._window()
        with self._lock:
            self.current_window = win
            now = self._clock()

        site = self._detect_site(win)

        knowledge = self.knowledge
        try:
            learned = knowledge.learned_rules() if knowledge is not None else None
            context = knowledge.context_text() if knowledge is not None else ""
        except Exception:
            log.exception("Could not read the context database")
            learned, context = None, ""

        verdict = classify_by_rules(
            win.exe, win.title,
            allowed_apps=rules.allowed_apps, blocked=rules.blocked, learned=learned, site=site,
        )
        if verdict is not None:
            self._apply(now, win, verdict, credit=True)
            return

        # Same app and title seen recently: reuse the last AI verdict (source 'cache').
        cache_key = ((win.exe or "").lower(), (win.title or "").strip().lower())
        if rules.ai_cache_minutes > 0:
            cached = self._ai_cache.get(cache_key)
            if cached is not None and 0 <= now - cached[0] <= rules.ai_cache_minutes * 60:
                self._apply(now, win, dict(cached[1]), credit=True)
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
                    context=context, site=site,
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
                    site=site,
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
        data = result.model_dump()
        if rules.ai_cache_minutes > 0:
            if len(self._ai_cache) > 300:
                self._ai_cache.clear()
            self._ai_cache[cache_key] = (now, dict(data, source="cache"))
        self._apply(now, win, data, credit=True)

    # ------------------------------------------------------------------ acting
    def _apply(self, now: float, win: ActiveWindow, verdict: dict, credit: bool) -> None:
        cfg = self._config()
        rules = cfg.rules
        verdict = dict(verdict)
        on_task = bool(verdict["on_task"])
        exe_key = (win.exe or "").lower()

        # Daily time budget: an on-task budgeted app becomes a distraction when used up.
        if on_task and self.knowledge is not None:
            budget_min = parse_budgets(rules.budgets).get(exe_key)
            if budget_min is not None:
                try:
                    used = self.knowledge.app_seconds_since(exe_key, day_start_ts(now))
                except Exception:
                    used = 0.0
                if used >= budget_min * 60:
                    verdict.update({
                        "on_task": False, "confidence": 1.0, "category": "distraction",
                        "evidence": f"Daily budget used up: {exe_key} has {budget_min} min per day",
                        "source": "budget",
                    })
                    on_task = False

        elapsed = 0.0 if self._prev_check_ts is None else min(max(0.0, now - self._prev_check_ts), 120.0)
        self._prev_check_ts = now
        secs = elapsed if (on_task and credit) else 0.0

        with self._lock:
            events = self.state.record_check(
                now, on_task=on_task, confidence=float(verdict.get("confidence", 0.0)),
                category=str(verdict.get("category", "unknown")),
                evidence=str(verdict.get("evidence", "")),
                source=str(verdict.get("source", "vision")),
                app=win.exe or "unknown", credit=credit,
                observed=str(verdict.get("observed", "")),
                sure=bool(verdict.get("sure", True)),
            )
            self._log_events(events, now)
            goal_pending = self.state.data.goal_met_pending_confirm
        if self.knowledge is not None:
            try:
                self.knowledge.add_check(
                    now, win.exe or "unknown", str(verdict.get("category", "unknown")),
                    on_task, float(verdict.get("confidence", 0.0)), str(verdict.get("source", "vision")),
                    secs=secs,
                )
            except Exception:
                log.exception("Could not record a check in the context database")

        if goal_pending:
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
        last = self._last_enforced.get(exe_key)
        # Act on the same app at most once per cooldown window.
        if last is not None and now2 - last < rules.nudge_cooldown_s:
            nudge = self._pick_nudge(cfg)
            action = "cooldown"
            notified = False
            last_nudge = self._last_nudge.get(exe_key, 0.0)
            if now2 - last_nudge >= rules.nudge_cooldown_s:
                self._last_nudge[exe_key] = now2
                self._notify_and_prompt(cfg, win, nudge)
                notified = True
            self._finish_nudge(app, action, nudge, notified, verdict)
            return

        if self._pending is not None:
            # A close warning is already on screen. One at a time.
            return

        if rules.close_warning_s > 0 and self._prompt is not None:
            self._start_pending(now2, win, verdict, rules)
            with self._lock:
                self.state.note_distraction_handled(app, "warning", "")
            self.history.add(
                "warning", app=app, category=str(verdict.get("category", "distraction")),
                reason=str(verdict.get("evidence", ""))[:200], seconds=rules.close_warning_s,
                source=str(verdict.get("source", "")),
            )
            return

        self._complete_close(win, verdict)

    def _notify_and_prompt(self, cfg: AppConfig, win: ActiveWindow, nudge: str) -> None:
        self._notify("Back to work", nudge, bool(cfg.rules.show_overlay))
        if self._prompt is not None and cfg.rules.show_overlay:
            self._prompt({
                "kind": "nudge", "title": "Back to work", "body": nudge,
                "app": win.exe or (win.title or "app")[:40], "seconds": 8,
            })

    def _finish_nudge(self, app: str, action: str, nudge: str, notified: bool, verdict: dict) -> None:
        with self._lock:
            self.state.note_distraction_handled(app, action, nudge)
        self.history.add(
            "nudge", app=app, category=str(verdict.get("category", "distraction")),
            reason=str(verdict.get("evidence", ""))[:200], action=action,
            nudge=nudge, notified=notified, source=str(verdict.get("source", "")),
        )

    def _complete_close(self, win: ActiveWindow, verdict: dict) -> None:
        cfg = self._config()
        rules = cfg.rules
        app = win.exe or (win.title or "unknown app")[:40]
        now2 = self._clock()
        exe_key = (win.exe or "").lower()
        outcome = self._enforce(win.hwnd, win.pid, win.exe, rules.action, rules.strict_mode)
        action = outcome or "none"
        self._last_enforced[exe_key] = now2
        if outcome in ("closed", "killed", "minimized"):
            self._follow_up = True
        nudge = self._pick_nudge(cfg)
        last_nudge = self._last_nudge.get(exe_key, 0.0)
        notified = False
        if now2 - last_nudge >= rules.nudge_cooldown_s:
            self._last_nudge[exe_key] = now2
            self._notify_and_prompt(cfg, win, nudge)
            notified = True
        self._finish_nudge(app, action, nudge, notified, verdict)

    # ------------------------------------------------------------------ close warning
    def _start_pending(self, now: float, win: ActiveWindow, verdict: dict, rules) -> None:
        with self._lock:
            self._pending_seq += 1
            token = self._pending_seq
            pending = _PendingClose(token=token, win=win, verdict=dict(verdict), deadline=now + rules.close_warning_s)
            self._pending = pending
        timer = threading.Timer(float(rules.close_warning_s), self._finish_pending, args=(token,))
        timer.daemon = True
        pending.timer = timer
        timer.start()
        if self._prompt is not None:
            self._prompt({
                "kind": "warning",
                "title": "Close this app?",
                "body": (
                    f"{win.exe or win.title or 'This app'} looks like a distraction. "
                    f"It closes in {rules.close_warning_s} seconds. Save your work, or tell FocusGate it was on-task."
                ),
                "app": win.exe or (win.title or "")[:40],
                "seconds": int(rules.close_warning_s),
                "deadline": pending.deadline,
            })

    def _finish_pending(self, token: int) -> None:
        with self._lock:
            pending = self._pending
            if pending is None or pending.token != token or pending.done:
                return
            pending.done = True
            self._pending = None
        try:
            self._complete_close(pending.win, pending.verdict)
        except Exception:
            log.exception("Pending close failed")

    def confirm_close_now(self) -> bool:
        """The user pressed 'Close now' on the warning banner."""
        with self._lock:
            pending = self._pending
            if pending is None:
                return False
            pending.done = True
            self._pending = None
            if pending.timer is not None:
                pending.timer.cancel()
        self._complete_close(pending.win, pending.verdict)
        return True

    def cancel_pending_on_task(self) -> bool:
        """The warning said the app is on-task: cancel the close and learn the app."""
        with self._lock:
            pending = self._pending
            if pending is None:
                return False
            pending.done = True
            self._pending = None
            if pending.timer is not None:
                pending.timer.cancel()
            now = self._clock()
        exe = (pending.win.exe or "").strip().lower()
        if exe:
            if self.knowledge is not None:
                try:
                    self.knowledge.add_correction(now, exe, "on_task", "From the close warning")
                except Exception:
                    log.exception("Could not save feedback from the warning")
            self.history.add("feedback", app=exe, verdict="on_task", source="warning")
            self._follow_up = True
            self._wake.set()
        return True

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
            snap["current_site"] = self._last_site
            snap["monitoring_active"] = self.state.monitoring_active(now)
            snap["within_schedule"] = within_schedule(self._config().rules, now)
            pending = self._pending
            snap["pending_warning"] = (
                {
                    "app": pending.win.exe or pending.win.title or "",
                    "remaining_s": max(0.0, pending.deadline - now),
                }
                if pending is not None else None
            )
            return snap
