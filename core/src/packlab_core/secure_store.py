"""Small secrets kept on this computer for this Windows user only (PL-0506).

Windows DPAPI (CryptProtectData, current-user scope, PackLab-specific entropy): only the
same Windows user on the same computer can decrypt the file. There is no plain-text
fallback: where DPAPI is not available nothing is stored and the person signs in again.
Used for the IdP refresh token, so a desktop restart need not open the browser again.
The files live in the user's AppLocalData, never in a project or in Git. Limit (as for all
DPAPI user-scope data): any program running as the same Windows user can decrypt it; the
entropy string is public, it only separates PackLab's data from other DPAPI users.
"""

from __future__ import annotations

import ctypes
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any

_ENTROPY = b"PackLab.Studio/secure_store/v1"
_FORMAT = b"PLSS1"


class _Blob(ctypes.Structure):
    _fields_ = [("cbData", ctypes.c_uint32), ("pbData", ctypes.POINTER(ctypes.c_char))]


def available() -> bool:
    return sys.platform == "win32"


def save(path: Path, value: dict[str, Any]) -> bool:
    """Encrypt ``value`` for this Windows user and write it atomically; False if not possible."""
    if not available():
        return False
    sealed = _protect(json.dumps(value, sort_keys=True).encode("utf-8"))
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=".tmp-")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(_FORMAT + sealed)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, target)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return True


def load(path: Path) -> dict[str, Any] | None:
    """The stored value, or None (missing, another user's or computer's file, tampered)."""
    if not available():
        return None
    try:
        data = Path(path).read_bytes()
        if not data.startswith(_FORMAT):
            return None
        value = json.loads(_unprotect(data[len(_FORMAT) :]))
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def delete(path: Path) -> None:
    Path(path).unlink(missing_ok=True)


def _protect(data: bytes) -> bytes:
    return _crypt(data, decrypt=False)


def _unprotect(data: bytes) -> bytes:
    return _crypt(data, decrypt=True)


def _crypt(data: bytes, *, decrypt: bool) -> bytes:
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    source = ctypes.create_string_buffer(data, len(data))
    entropy = ctypes.create_string_buffer(_ENTROPY, len(_ENTROPY))
    blob_in = _Blob(len(data), ctypes.cast(source, ctypes.POINTER(ctypes.c_char)))
    blob_entropy = _Blob(len(_ENTROPY), ctypes.cast(entropy, ctypes.POINTER(ctypes.c_char)))
    blob_out = _Blob()
    flags = 0x1  # CRYPTPROTECT_UI_FORBIDDEN: never show a prompt
    if decrypt:
        ok = crypt32.CryptUnprotectData(
            ctypes.byref(blob_in),
            None,
            ctypes.byref(blob_entropy),
            None,
            None,
            flags,
            ctypes.byref(blob_out),
        )
    else:
        ok = crypt32.CryptProtectData(
            ctypes.byref(blob_in),
            "PackLab",
            ctypes.byref(blob_entropy),
            None,
            None,
            flags,
            ctypes.byref(blob_out),
        )
    if not ok:
        raise ValueError("dpapi_failed")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(blob_out.pbData)


__all__ = ["available", "delete", "load", "save"]
