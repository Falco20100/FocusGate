"""Version comparison and the GitHub release check (no Qt here, easy to test)."""

from __future__ import annotations

import json
import urllib.request

RELEASES_API = "https://api.github.com/repos/Falco20100/FocusGate/releases/latest"
RELEASES_PAGE = "https://github.com/Falco20100/FocusGate/releases/latest"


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
        shown = str(latest or "").strip().lstrip("vV") or str(latest)
        return True, f"FocusGate {shown} is available. You have {current}."
    return False, f"FocusGate {current} is the newest version."


def fetch_latest_release(current_version: str, timeout: float = 8.0) -> tuple[bool, str, str]:
    """Ask GitHub for the newest release. Return (update_available, message, release_url).

    Raises on network or data errors; callers decide how to show or hide them.
    """
    request = urllib.request.Request(
        RELEASES_API,
        headers={"User-Agent": f"FocusGate/{current_version}", "Accept": "application/vnd.github+json"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        data = json.loads(response.read().decode("utf-8"))
    latest = str(data.get("tag_name") or "").strip()
    if not latest:
        return False, "No release found on GitHub yet.", ""
    newer, message = compare_versions(current_version, latest)
    url = str(data.get("html_url") or "")
    return newer, message, url
