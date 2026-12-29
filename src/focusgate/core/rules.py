"""Deterministic rule matching: allowed apps, blocked apps and title keywords."""

from __future__ import annotations

from dataclasses import dataclass

# Browsers whose active tab address can come from the FocusGate browser extension.
BROWSER_EXES = {
    "chrome.exe",
    "msedge.exe",
    "firefox.exe",
    "brave.exe",
    "opera.exe",
    "vivaldi.exe",
    "arc.exe",
    "waterfox.exe",
}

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


def site_host(url: str) -> str:
    """Lower-case host of a URL ('https://www.Reddit.com/r/x' -> 'www.reddit.com')."""
    from urllib.parse import urlsplit

    text = (url or "").strip()
    if not text:
        return ""
    if "://" not in text:
        text = "http://" + text
    try:
        return (urlsplit(text).hostname or "").lower()
    except ValueError:
        return ""


def match_site(entries: list[str], site: str) -> str | None:
    """Match a site rule against a URL.

    A bare domain like 'reddit.com' matches that domain and its subdomains.
    A rule with a path or '?' matches any URL that contains it, e.g. 'youtube.com/@course'.
    """
    text = (site or "").strip().lower()
    if not text:
        return None
    host = site_host(text)
    for entry in entries:
        rule = (entry or "").strip().lower()
        if not rule or is_exe_entry(rule):
            continue
        if "://" in rule:
            rule = rule.split("://", 1)[1]
        if "/" in rule or "?" in rule:
            if rule in text or ("://" not in text and rule in "http://" + text):
                return entry
            continue
        bare = rule[4:] if rule.startswith("www.") else rule
        if host == bare or host.endswith("." + bare) or host == rule:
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
    site: str = "",
    blocked_sites: list[str] | None = None,
    allowed_sites: list[str] | None = None,
    private_apps: list[str] | None = None,
    private_sites: list[str] | None = None,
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
    hit = match_exe(private_apps or [], exe)
    if hit:
        return {
            "on_task": True, "confidence": 0.0, "category": "neutral",
            "evidence": f"{hit} is private: no screenshot, no AI check", "source": "private", "matched": hit,
        }
    hit = match_site(private_sites or [], site)
    if hit:
        return {
            "on_task": True, "confidence": 0.0, "category": "neutral",
            "evidence": f"{hit} is private: no screenshot, no AI check", "source": "private", "matched": hit,
        }
    hit = match_exe(allowed_apps, exe)
    if hit:
        return {
            "on_task": True, "confidence": 1.0, "category": "study",
            "evidence": f"{hit} is on your allowed list", "source": "rules", "matched": hit,
        }
    hit = match_site(allowed_sites or [], site)
    if hit:
        return {
            "on_task": True, "confidence": 1.0, "category": "study",
            "evidence": f"{hit} is on your allowed sites", "source": "rules", "matched": hit,
        }
    hit = match_exe(blocked, exe)
    if hit:
        return {
            "on_task": False, "confidence": 1.0, "category": "distraction",
            "evidence": f"{hit} is on your blocked list", "source": "rules", "matched": hit,
        }
    hit = match_site(blocked_sites or [], site)
    if hit:
        return {
            "on_task": False, "confidence": 1.0, "category": "distraction",
            "evidence": f"{hit} is on your blocked sites", "source": "rules", "matched": hit,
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
    site_text = (site or "").strip()
    title_text = f"{title or ''} {site_text}".strip()
    where = "Window title or page address" if site_text else "Window title"
    hit = match_keyword(blocked, title_text)
    if hit:
        return {
            "on_task": False, "confidence": 1.0, "category": "distraction",
            "evidence": f"{where} contains '{hit}'", "source": "rules", "matched": hit,
        }
    if use_fallback_keywords:
        hit = match_keyword(fallback_keywords or [], title_text)
        if hit:
            return {
                "on_task": False, "confidence": 0.6, "category": "distraction",
                "evidence": f"{where} contains '{hit}'", "source": "fallback", "matched": hit,
            }
    return None
