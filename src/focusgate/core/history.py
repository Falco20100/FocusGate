"""Append-only local history (metadata only, never screenshots or keys)."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from .. import paths

MAX_LINES = 5000


class History:
    def __init__(self, path: Path | None = None) -> None:
        self._path = path or paths.history_path()

    def add(self, kind: str, **fields: Any) -> dict[str, Any]:
        entry = {"ts": time.time(), "type": kind, **fields}
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with self._path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
            self._trim_if_needed()
        except OSError:
            pass
        return entry

    def recent(self, limit: int = 50, kind: str | None = None) -> list[dict[str, Any]]:
        """Newest first."""
        entries = self._read_all()
        if kind is not None:
            entries = [e for e in entries if e.get("type") == kind]
        entries.reverse()
        return entries[:limit]

    def clear(self) -> None:
        try:
            self._path.unlink()
        except FileNotFoundError:
            pass
        except OSError:
            pass

    def _read_all(self) -> list[dict[str, Any]]:
        try:
            lines = self._path.read_text(encoding="utf-8").splitlines()
        except OSError:
            return []
        out: list[dict[str, Any]] = []
        for line in lines:
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(item, dict):
                out.append(item)
        return out

    def _trim_if_needed(self) -> None:
        try:
            lines = self._path.read_text(encoding="utf-8").splitlines()
        except OSError:
            return
        if len(lines) <= MAX_LINES:
            return
        keep = lines[-MAX_LINES:]
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text("\n".join(keep) + "\n", encoding="utf-8")
        tmp.replace(self._path)
