"""OCR fallback using the Windows built-in OCR engine (no extra download)."""

from __future__ import annotations

import asyncio

MAX_OCR_CHARS = 1200


def ocr_jpeg(jpeg_bytes: bytes) -> str:
    """Return recognized text from a JPEG, or "" on any failure."""
    try:
        from .capture import to_png

        png = to_png(jpeg_bytes)
        text = asyncio.run(_ocr_png(png))
        return " ".join(text.split())[:MAX_OCR_CHARS]
    except Exception:
        return ""


async def _ocr_png(png_bytes: bytes) -> str:
    from winsdk.windows.graphics.imaging import BitmapDecoder
    from winsdk.windows.media.ocr import OcrEngine
    from winsdk.windows.storage.streams import DataWriter, InMemoryRandomAccessStream

    engine = OcrEngine.try_create_from_user_profile_languages()
    if engine is None:
        return ""
    stream = InMemoryRandomAccessStream()
    writer = DataWriter(stream.get_output_stream_at(0))
    writer.write_bytes(png_bytes)
    await writer.store_async()
    await writer.flush_async()
    stream.seek(0)
    decoder = await BitmapDecoder.create_async(stream)
    bitmap = await decoder.get_software_bitmap_async()
    result = await engine.recognize_async(bitmap)
    return result.text or ""


def ocr_available() -> bool:
    try:
        from winsdk.windows.media.ocr import OcrEngine  # noqa: F401

        return OcrEngine.try_create_from_user_profile_languages() is not None
    except Exception:
        return False
