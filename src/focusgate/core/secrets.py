"""API key storage encrypted with Windows DPAPI (per Windows user account)."""

from __future__ import annotations

import base64
import json
from pathlib import Path

from .. import paths


def _dpapi_available() -> bool:
    try:
        import win32crypt  # noqa: F401
        return True
    except Exception:
        return False


def _protect(text: str) -> str:
    import win32crypt

    blob = win32crypt.CryptProtectData(text.encode("utf-8"), "FocusGate API key", None, None, None, 0)
    return base64.b64encode(blob).decode("ascii")


def _unprotect(token: str) -> str:
    import win32crypt

    blob = win32crypt.CryptUnprotectData(base64.b64decode(token.encode("ascii")), None, None, None, 0)
    # CryptUnprotectData returns (description, data) in pywin32
    data = blob[1] if isinstance(blob, tuple) else blob
    return data.decode("utf-8")


class SecretStore:
    """Stores the provider API key in secrets.dat. Values are DPAPI-encrypted."""

    def __init__(self, path: Path | None = None) -> None:
        self._path = path or paths.secrets_path()

    def _read(self) -> dict[str, str]:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, json.JSONDecodeError):
            return {}

    def _write(self, data: dict[str, str]) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._path.write_text(json.dumps(data), encoding="utf-8")

    def set_api_key(self, key: str) -> None:
        key = (key or "").strip()
        data = self._read()
        if not key:
            data.pop("api_key", None)
        else:
            if not _dpapi_available():
                raise RuntimeError("Windows DPAPI is not available on this system.")
            data["api_key"] = _protect(key)
        self._write(data)

    def get_api_key(self) -> str:
        token = self._read().get("api_key")
        if not token:
            return ""
        if not _dpapi_available():
            return ""
        try:
            return _unprotect(token)
        except Exception:
            return ""

    def has_api_key(self) -> bool:
        return bool(self._read().get("api_key"))

    def clear(self) -> None:
        try:
            self._path.unlink()
        except OSError:
            pass
