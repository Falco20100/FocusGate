"""Version comparison, the GitHub release check and installer download (no Qt here)."""

from __future__ import annotations

import hashlib
import json
import urllib.request
from pathlib import Path
from typing import Callable, NamedTuple

RELEASES_API = "https://api.github.com/repos/Falco20100/FocusGate/releases/latest"
RELEASES_PAGE = "https://github.com/Falco20100/FocusGate/releases/latest"
MIN_INSTALLER_BYTES = 20 * 1024 * 1024


class ReleaseInfo(NamedTuple):
    """What the newest GitHub release tells us."""

    newer: bool
    message: str
    page_url: str = ""
    installer_url: str = ""
    installer_name: str = ""
    installer_size: int = 0
    installer_sha256: str = ""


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


def _pick_installer_asset(assets) -> dict:
    for asset in assets or []:
        if not isinstance(asset, dict):
            continue
        name = str(asset.get("name") or "")
        lower = name.lower()
        if lower.startswith("focusgate-setup-") and lower.endswith(".exe"):
            return asset
    return {}


def fetch_latest_release(current_version: str, timeout: float = 8.0) -> ReleaseInfo:
    """Ask GitHub for the newest release. Raises on network or data errors."""
    request = urllib.request.Request(
        RELEASES_API,
        headers={"User-Agent": f"FocusGate/{current_version}", "Accept": "application/vnd.github+json"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        data = json.loads(response.read().decode("utf-8"))
    latest = str(data.get("tag_name") or "").strip()
    if not latest:
        return ReleaseInfo(False, "No release found on GitHub yet.")
    newer, message = compare_versions(current_version, latest)
    page_url = str(data.get("html_url") or "")
    asset = _pick_installer_asset(data.get("assets"))
    digest = str(asset.get("digest") or "").strip().lower()
    sha256 = digest.split("sha256:", 1)[1].strip() if digest.startswith("sha256:") else ""
    try:
        size = int(asset.get("size") or 0)
    except (TypeError, ValueError):
        size = 0
    return ReleaseInfo(
        newer,
        message,
        page_url,
        str(asset.get("browser_download_url") or ""),
        str(asset.get("name") or ""),
        size,
        sha256,
    )


def download_installer(
    url: str,
    dest_dir: Path,
    expected_name: str = "",
    expected_sha256: str = "",
    progress: Callable[[int | None], None] | None = None,
    timeout: float = 60.0,
    min_bytes: int = MIN_INSTALLER_BYTES,
) -> Path:
    """Download the installer into dest_dir and check it. Return the file path.

    Raises ValueError for a bad file and OSError or URLError for network errors.
    A bad file is deleted before the error is raised.
    """
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    name = Path(expected_name).name if expected_name else "FocusGate-Setup.exe"
    if not name.lower().endswith(".exe"):
        name += ".exe"
    dest = dest_dir / name
    request = urllib.request.Request(url, headers={"User-Agent": "FocusGate updater"})
    digest = hashlib.sha256()
    got = 0
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            length_text = str(response.headers.get("Content-Length") or "")
            total = int(length_text) if length_text.isdigit() else 0
            with open(dest, "wb") as fh:
                while True:
                    chunk = response.read(1024 * 1024)
                    if not chunk:
                        break
                    fh.write(chunk)
                    digest.update(chunk)
                    got += len(chunk)
                    if progress:
                        progress(min(100, int(got * 100 / total)) if total else None)
    except Exception:
        dest.unlink(missing_ok=True)
        raise
    if got < min_bytes:
        dest.unlink(missing_ok=True)
        raise ValueError("The download is too small to be the FocusGate installer.")
    with open(dest, "rb") as fh:
        head = fh.read(2)
    if head != b"MZ":
        dest.unlink(missing_ok=True)
        raise ValueError("The downloaded file is not a Windows program.")
    if expected_sha256 and digest.hexdigest().lower() != expected_sha256.lower():
        dest.unlink(missing_ok=True)
        raise ValueError("The downloaded installer did not pass the security check.")
    return dest
