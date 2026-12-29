"""Deterministic rule matching: allowed apps, blocked apps and title keywords."""

from __future__ import annotations

from dataclasses import dataclass

# Processes FocusGate must never close or minimize.
NEVER_TOUCH = {
    "explorer.exe",
    "focusgate.exe",
    "dwm.exe",
    "winlogon.exe",
    "logonui.exe",
    "lockapp.exe",
    "sihost.exe",
    "taskmgr.exe",
    "csrss.exe",
    "wininit.exe",
    "services.exe",
    "lsass.exe",
    "smss.exe",
    "system",
    "registry",
    "searchhost.exe",
    "startmenuexperiencehost.exe",
    "shellexperiencehost.exe",
    "textinputhost.exe",
    "applicationframehost.exe",
}


def is_exe_entry(entry: str) -> bool:
    return entry.strip().lower().endswith(".exe")


def match_exe(entries: list[str], exe: str) -> str | None:
    """Return the matching exe entry, or None. Matching is case-insensitive."""
    if not exe:
        return None
    target = exe.strip().lower()
    for entry in entries:
        if is_exe_entry(entry) and entry.strip().lower() == target:
            return entry
    return None


def match_keyword(entries: list[str], title: str) -> str | None:
    """Return the first non-exe entry found in the window title, or None."""
    if not title:
        return None
    lowered = title.lower()
    for entry in entries:
        if not is_exe_entry(entry) and entry.strip().lower() in lowered:
            return entry
    return None


def classify_by_rules(
    exe: str,
    title: str,
    *,
    allowed_apps: list[str],
    blocked: list[str],
    own_exe: str = "focusgate.exe",
    use_fallback_keywords: bool = False,
    fallback_keywords: list[str] | None = None,
    learned: dict[str, str] | None = None,
) -> dict | None:
    """Apply the fast rules.

    Order: FocusGate and system windows, allowed apps, blocked apps, learned
    feedback rules, blocked title keywords, optional fallback keywords.

    Returns None when the AI is needed. Otherwise returns a dict with keys
    on_task, confidence, category, evidence, source, matched.
    """
    exe_l = (exe or "").strip().lower()
    if exe_l == own_exe.lower() or exe_l in {"focusgate.exe"}:
        return {
            "on_task": True, "confidence": 1.0, "category": "neutral",
            "evidence": "FocusGate window", "source": "rules", "matched": "FocusGate",
        }
    if exe_l in NEVER_TOUCH:
        return {
            "on_task": True, "confidence": 1.0, "category": "neutral",
            "evidence": "Windows system window", "source": "rules", "matched": exe,
        }
    hit = match_exe(allowed_apps, exe)
    if hit:
        return {
            "on_task": True, "confidence": 1.0, "category": "study",
            "evidence": f"{hit} is on your allowed list", "source": "rules", "matched": hit,
        }
    hit = match_exe(blocked, exe)
    if hit:
        return {
            "on_task": False, "confidence": 1.0, "category": "distraction",
            "evidence": f"{hit} is on your blocked list", "source": "rules", "matched": hit,
        }
    rule = (learned or {}).get(exe_l)
    if rule == "on_task":
        return {
            "on_task": True, "confidence": 0.95, "category": "study",
            "evidence": f"Your feedback says {exe} is on-task", "source": "learned", "matched": exe,
        }
    if rule == "distraction":
        return {
            "on_task": False, "confidence": 0.95, "category": "distraction",
            "evidence": f"Your feedback says {exe} is a distraction", "source": "learned", "matched": exe,
        }
    hit = match_keyword(blocked, title)
    if hit:
        return {
            "on_task": False, "confidence": 1.0, "category": "distraction",
            "evidence": f"Window title contains '{hit}'", "source": "rules", "matched": hit,
        }
    if use_fallback_keywords:
        hit = match_keyword(fallback_keywords or [], title)
        if hit:
            return {
                "on_task": False, "confidence": 0.6, "category": "distraction",
                "evidence": f"Window title contains '{hit}'", "source": "fallback", "matched": hit,
            }
    return None
