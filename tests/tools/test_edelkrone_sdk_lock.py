"""The capture station's optional SDK lock: every file pinned by version and SHA-256."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LOCK = ROOT / "tools/packaging/edelkrone-sdk-win-amd64-cp312.lock.txt"
REGISTER = ROOT / "docs/architecture/DEPENDENCY_LICENSE_REGISTER.md"
# bleak 3.1.0 on win32 (its Requires-Dist) plus what those need, and the SDK itself
EXPECTED = {
    "edelkrone",
    "bleak",
    "typing-extensions",
    "winrt-runtime",
    "winrt-windows-devices-bluetooth",
    "winrt-windows-devices-bluetooth-advertisement",
    "winrt-windows-devices-bluetooth-genericattributeprofile",
    "winrt-windows-devices-enumeration",
    "winrt-windows-devices-radios",
    "winrt-windows-foundation",
    "winrt-windows-foundation-collections",
    "winrt-windows-storage-streams",
}


def _requirements() -> dict[str, tuple[str, str]]:
    text = LOCK.read_text("utf-8").replace("\\\n", " ")
    pinned: dict[str, tuple[str, str]] = {}
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        match = re.fullmatch(r"([a-z0-9-]+)==(\S+)\s+--hash=sha256:([0-9a-f]{64})", line.strip())
        assert match, line
        pinned[match.group(1)] = (match.group(2), match.group(3))
    return pinned


def test_every_package_is_pinned_with_one_sha256() -> None:
    assert set(_requirements()) == EXPECTED


def test_the_sdk_pin_is_the_reviewed_owner_copy_and_the_register_names_the_lock() -> None:
    version, digest = _requirements()["edelkrone"]
    register = REGISTER.read_text("utf-8")
    assert version == "0.1.6" and digest in register
    assert LOCK.relative_to(ROOT).as_posix() in register
    licences = re.findall(r"bytes\) licence (\S+)", LOCK.read_text("utf-8"))
    assert set(licences) == {"MIT", "PSF-2.0"} and len(licences) == len(EXPECTED)
