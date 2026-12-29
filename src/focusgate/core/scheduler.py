"""Random check interval, study hours, weekly days, blocks and exam mode."""

from __future__ import annotations

import random
from datetime import date

MIN_INTERVAL_S = 2
MAX_INTERVAL_S = 300

_DAY_NAMES = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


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


def parse_days(text: str) -> list[int]:
    """'mon-fri, sun' -> [0, 1, 2, 3, 4, 6]. Empty input -> [] (every day).

    Also accepts numbers 0-6 (0 = Monday). Raises ValueError on bad input.
    """
    raw = str(text or "").strip().lower()
    if not raw:
        return []
    days: set[int] = set()
    for part in raw.replace(";", ",").split(","):
        chunk = part.strip()
        if not chunk:
            continue
        if "-" in chunk:
            left, _, right = chunk.partition("-")
            a, b = _day_index(left.strip()), _day_index(right.strip())
            if a <= b:
                days.update(range(a, b + 1))
            else:
                days.update(range(a, 7))
                days.update(range(0, b + 1))
        else:
            days.add(_day_index(chunk))
    return sorted(days)


def format_days(days: list[int]) -> str:
    return ",".join(_DAY_NAMES[d] for d in sorted(set(days)))


def _day_index(token: str) -> int:
    if token.isdigit():
        value = int(token)
        if 0 <= value <= 6:
            return value
        raise ValueError(f"Day '{token}' must be between 0 (Monday) and 6 (Sunday).")
    for index, name in enumerate(_DAY_NAMES):
        if token == name or token == name + "day" or (token == "tues" and name == "tue") or (token == "thurs" and name == "thu"):
            return index
    raise ValueError(f"Unknown day '{token}'. Use mon, tue, wed, thu, fri, sat, sun.")


def parse_blocks(text: str) -> list[tuple[int, int]]:
    """'16:00-19:00, 20:30-22:00' -> [(960, 1140), (1230, 1320)] in minutes."""
    raw = str(text or "").strip()
    if not raw:
        return []
    blocks: list[tuple[int, int]] = []
    for part in raw.replace(";", ",").split(","):
        chunk = part.strip()
        if not chunk:
            continue
        if "-" not in chunk:
            raise ValueError(f"Study block '{chunk}' must look like HH:MM-HH:MM, for example 16:00-19:00.")
        left, _, right = chunk.partition("-")
        try:
            start = _strict_hhmm(left.strip())
            end = _strict_hhmm(right.strip())
        except ValueError as exc:
            raise ValueError(f"Study block '{chunk}' must look like HH:MM-HH:MM, for example 16:00-19:00.") from exc
        if start == end:
            raise ValueError(f"Study block '{chunk}' starts and ends at the same time.")
        blocks.append((start, end))
    return blocks


def _strict_hhmm(text: str) -> int:
    parts = text.split(":")
    if len(parts) != 2 or not parts[0].isdigit() or not parts[1].isdigit():
        raise ValueError("bad time")
    hour, minute = int(parts[0]), int(parts[1])
    if hour > 23 or minute > 59:
        raise ValueError("bad time")
    return hour * 60 + minute


def _in_range(start: int, end: int, current: int) -> bool:
    if start == end:
        return True
    if start < end:
        return start <= current < end
    return current >= start or current < end


def exam_mode_active(rules, now: float) -> bool:
    """True while the exam-mode date is today or in the future."""
    until = str(getattr(rules, "exam_mode_until", "") or "").strip()
    if not until:
        return False
    try:
        return date.fromtimestamp(now).isoformat() <= until
    except ValueError:
        return False


def within_schedule(rules, now: float) -> bool:
    """True when checks are allowed at local time 'now'.

    Supports selected weekdays (Mon=0), several study blocks and overnight ranges.
    """
    if not getattr(rules, "schedule_enabled", False):
        return True
    import time as _time

    local = _time.localtime(now)
    days = parse_days(getattr(rules, "schedule_days", ""))
    if days and local.tm_wday not in days:
        return False
    current = local.tm_hour * 60 + local.tm_min
    blocks = parse_blocks(getattr(rules, "schedule_blocks", ""))
    if not blocks:
        start = hhmm_to_minutes(getattr(rules, "schedule_start", "00:00"), 0)
        end = hhmm_to_minutes(getattr(rules, "schedule_end", "23:59"), 23 * 60 + 59)
        blocks = [(start, end)]
    return any(_in_range(start, end, current) for start, end in blocks)
