"""Version comparison for the update check (no network here, easy to test)."""

from __future__ import annotations


def parse_version(text: str) -> tuple[int, ...]:
    cleaned = str(text or "").strip().lstrip("vV")
    parts: list[int] = []
    for chunk in cleaned.replace("-", ".").replace("+", ".").split("."):
        digits = "".join(ch for ch in chunk if ch.isdigit())
        if digits:
            parts.append(int(digits))
        elif parts:
            break
    return tuple(parts) if parts else (0,)


def compare_versions(current: str, latest: str) -> tuple[bool, str]:
    """Return (update_available, message) for the running version and the newest tag."""
    cur, new = parse_version(current), parse_version(latest)
    length = max(len(cur), len(new))
    cur = cur + (0,) * (length - len(cur))
    new = new + (0,) * (length - len(new))
    if new > cur:
        return True, f"FocusGate {latest} is available. You have {current}."
    return False, f"FocusGate {current} is the newest version."
