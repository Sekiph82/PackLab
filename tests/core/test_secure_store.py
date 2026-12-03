"""PL-0506: refresh-token storage protected by Windows DPAPI, never plain text."""

from __future__ import annotations

from pathlib import Path

import pytest

from packlab_core import secure_store

pytestmark = pytest.mark.skipif(not secure_store.available(), reason="Windows DPAPI only")


def test_a_round_trip_never_writes_the_secret_in_clear(tmp_path: Path) -> None:
    path = tmp_path / "signin.bin"
    value = {"refresh_token": "rt-very-secret-123", "issuer": "https://idp.example.com"}
    assert secure_store.save(path, value)
    raw = path.read_bytes()
    assert b"rt-very-secret-123" not in raw and b"refresh_token" not in raw
    assert secure_store.load(path) == value
    secure_store.delete(path)
    assert secure_store.load(path) is None


def test_a_tampered_or_foreign_file_is_ignored(tmp_path: Path) -> None:
    path = tmp_path / "signin.bin"
    secure_store.save(path, {"refresh_token": "x"})
    data = bytearray(path.read_bytes())
    data[-5] ^= 0xFF
    path.write_bytes(bytes(data))
    assert secure_store.load(path) is None
    path.write_bytes(b'{"refresh_token": "plain"}')  # a plain-text file is never trusted
    assert secure_store.load(path) is None
