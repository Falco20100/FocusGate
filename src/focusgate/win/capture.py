"""Screen capture. Images stay in memory only; nothing is written to disk."""

from __future__ import annotations

import io
from dataclasses import dataclass

from PIL import Image

from .window import ActiveWindow, get_active_window, window_rect

DEFAULT_MAX_WIDTH = 960
DEFAULT_JPEG_QUALITY = 70


@dataclass
class Screenshot:
    jpeg: bytes
    width: int
    height: int
    is_black: bool = False


def _monitor_for_window(sct, win: ActiveWindow) -> dict:
    """Pick the monitor that holds the center of the active window."""
    monitors = sct.monitors
    if len(monitors) <= 2 or not win.hwnd:
        return monitors[1] if len(monitors) > 1 else monitors[0]
    rect = window_rect(win.hwnd)
    if not rect:
        return monitors[1]
    cx = (rect[0] + rect[2]) // 2
    cy = (rect[1] + rect[3]) // 2
    for mon in monitors[1:]:
        left, top = mon["left"], mon["top"]
        if left <= cx < left + mon["width"] and top <= cy < top + mon["height"]:
            return mon
    return monitors[1]


def _too_dark(img: Image.Image) -> bool:
    small = img.convert("L").resize((16, 16))
    pixels = list(small.getdata())
    return (sum(pixels) / len(pixels)) < 4.0


def capture_screen(
    win: ActiveWindow | None = None,
    max_width: int = DEFAULT_MAX_WIDTH,
    quality: int = DEFAULT_JPEG_QUALITY,
) -> Screenshot | None:
    """Grab the active monitor and return a downscaled JPEG in memory."""
    try:
        import mss
    except Exception:
        return None
    win = win or get_active_window()
    try:
        with mss.mss() as sct:
            mon = _monitor_for_window(sct, win)
            raw = sct.grab(mon)
            img = Image.frombytes("RGB", raw.size, raw.rgb)
    except Exception:
        return None
    if max_width and img.width > max_width:
        ratio = max_width / img.width
        img = img.resize((max_width, max(1, int(img.height * ratio))), Image.LANCZOS)
    is_black = _too_dark(img)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality, optimize=True)
    return Screenshot(jpeg=buf.getvalue(), width=img.width, height=img.height, is_black=is_black)


def to_png(jpeg: bytes) -> bytes:
    """Convert JPEG bytes to PNG bytes (needed by Windows OCR)."""
    img = Image.open(io.BytesIO(jpeg))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()
