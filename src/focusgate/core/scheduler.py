"""Random check interval."""

from __future__ import annotations

import random

MIN_INTERVAL_S = 2
MAX_INTERVAL_S = 300


def next_delay(min_s: float, max_s: float, rng: random.Random | None = None) -> float:
    """Uniform random delay in [min_s, max_s] seconds."""
    if max_s < min_s:
        min_s, max_s = max_s, min_s
    r = rng or random
    return r.uniform(min_s, max_s)


def credit_cap(min_s: float, max_s: float) -> float:
    """Maximum gap (seconds) between two checks that can still earn study credit."""
    return max(max_s * 2.0, 10.0)


def hhmm_to_minutes(text: str, default: int = 0) -> int:
    try:
        hour, minute = str(text or "").strip().split(":")
        return int(hour) * 60 + int(minute)
    except (ValueError, AttributeError):
        return default


def within_schedule(rules, now: float) -> bool:
    """True when checks are allowed at local time 'now' (handles overnight ranges)."""
    if not getattr(rules, "schedule_enabled", False):
        return True
    import time as _time

    local = _time.localtime(now)
    current = local.tm_hour * 60 + local.tm_min
    start = hhmm_to_minutes(getattr(rules, "schedule_start", "00:00"), 0)
    end = hhmm_to_minutes(getattr(rules, "schedule_end", "23:59"), 23 * 60 + 59)
    if start == end:
        return True
    if start < end:
        return start <= current < end
    return current >= start or current < end
