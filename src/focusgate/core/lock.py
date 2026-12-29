"""Optional commitment lock: a passphrase hash for pause and break unlock."""

from __future__ import annotations

import hashlib
import hmac
import os

_ITERATIONS = 120_000
_PREFIX = "pbkdf2_sha256"


def hash_passphrase(passphrase: str) -> str:
    """Return a salted hash string 'pbkdf2_sha256$iterations$salt$hash'."""
    text = (passphrase or "").strip()
    if len(text) < 4:
        raise ValueError("Use a passphrase of at least 4 characters.")
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", text.encode("utf-8"), salt, _ITERATIONS)
    return f"{_PREFIX}${_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_passphrase(passphrase: str, stored: str) -> bool:
    """Check a passphrase against a stored hash. False on any bad input."""
    try:
        prefix, iterations, salt_hex, digest_hex = (stored or "").split("$")
        if prefix != _PREFIX:
            return False
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(digest_hex)
        actual = hashlib.pbkdf2_hmac(
            "sha256", (passphrase or "").strip().encode("utf-8"), salt, int(iterations)
        )
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError):
        return False
