"""DPAPI key storage tests (Windows)."""

from __future__ import annotations

import sys

import pytest

from focusgate.core.secrets import SecretStore

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="DPAPI is Windows only")


def test_api_key_roundtrip_and_ciphertext(data_dir):
    store = SecretStore()
    assert store.has_api_key() is False
    assert store.get_api_key() == ""
    store.set_api_key("sk-test-1234567890")
    raw = (data_dir / "secrets.dat").read_bytes()
    assert b"sk-test-1234567890" not in raw  # not plaintext on disk
    assert SecretStore().get_api_key() == "sk-test-1234567890"
    assert SecretStore().has_api_key() is True
    store.set_api_key("")
    assert store.has_api_key() is False
    assert store.get_api_key() == ""
