from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

from packlab_studio import branding
from packlab_studio.app import _write_ownerdev_startup_failure, create_application
from packlab_studio.shell import StudioMainWindow

ROOT = Path(__file__).resolve().parents[2]
ICON = ROOT / "apps/windows-studio/assets/branding/PackLab.ico"


def test_canonical_icon_and_brand_manifest_match() -> None:
    digest = hashlib.sha256(ICON.read_bytes()).hexdigest()
    manifest = json.loads((ICON.parent / "icon_manifest.json").read_text(encoding="utf-8"))
    asset = manifest["assets"][0]
    assert asset["path"] == "apps/windows-studio/assets/branding/PackLab.ico"
    assert asset["source_sha256"] == digest
    assert asset["copied_sha256"] == digest
    assert asset["license_identifier"] == "LicenseRef-PackLab-Proprietary-Internal-Use"
    assert asset["provenance_class"] == "PACKLAB_OWNED"
    assert asset["origin"] == "OWNER_DECLARED_ORIGINAL_CUSTOM_AI_GENERATED_ARTWORK"
    assert "NOT_INDEPENDENTLY_PERFORMED" in asset["third_party_asset_audit"]


def test_icon_helper_falls_back_without_crashing(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(branding, "packlab_data_root", lambda: tmp_path)
    assert branding.application_icon().isNull()


def test_application_and_window_use_canonical_icon(monkeypatch) -> None:
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = create_application(["packlab-ownerdev-test"])
    window = StudioMainWindow()
    assert branding.icon_path() == ICON
    assert not app.windowIcon().isNull()
    assert not window.windowIcon().isNull()
    window.close()
    app.processEvents()


def test_app_user_model_id_is_guarded_on_non_windows(monkeypatch) -> None:
    monkeypatch.setattr(branding.os, "name", "posix")
    assert branding.set_windows_app_user_model_id() is False


def test_app_user_model_id_uses_explicit_windows_identity(monkeypatch) -> None:
    calls: list[str] = []
    monkeypatch.setattr(branding.os, "name", "nt")
    monkeypatch.setattr(
        branding.ctypes,
        "windll",
        SimpleNamespace(
            shell32=SimpleNamespace(
                SetCurrentProcessExplicitAppUserModelID=lambda value: calls.append(value) or 0
            )
        ),
        raising=False,
    )
    assert branding.set_windows_app_user_model_id() is True
    assert calls == ["PackLab.Studio"]


def test_ownerdev_startup_failure_log_contains_local_traceback_and_identity(
    monkeypatch, tmp_path: Path
) -> None:
    log_path = tmp_path / "OwnerDev" / "logs" / "startup.log"
    monkeypatch.setenv("PACKLAB_OWNERDEV_STARTUP_LOG", str(log_path))
    monkeypatch.setenv("PACKLAB_OWNERDEV_SOURCE_SHA", "a" * 40)
    monkeypatch.setenv("PACKLAB_OWNERDEV_STUDIO_VERSION", "0.1.0")
    try:
        raise RuntimeError("controlled startup failure")
    except RuntimeError as error:
        _write_ownerdev_startup_failure(error, enabled=True)
    log = log_path.read_text(encoding="utf-8")
    assert "deployed_sha=" + "a" * 40 in log
    assert "studio_version=0.1.0" in log
    assert "exception_type=RuntimeError" in log
    assert "exception_message=controlled startup failure" in log
    assert "traceback:" in log and "RuntimeError: controlled startup failure" in log


def test_window_taskbar_identity_is_packlab(monkeypatch) -> None:
    """The taskbar button gets PackLab's identity and icon (the process is pythonw.exe)."""
    import ctypes
    import os

    seen: list[int] = []
    monkeypatch.setattr("packlab_studio.shell.set_window_taskbar_identity", seen.append)
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = create_application(["packlab-taskbar-test"])
    window = StudioMainWindow()
    window.close()
    app.processEvents()
    assert len(seen) == 1  # the main window sets it on its own native handle
    if os.name != "nt":
        return
    user32 = ctypes.windll.user32
    user32.CreateWindowExW.restype = ctypes.c_void_p
    user32.CreateWindowExW.argtypes = [ctypes.c_ulong, ctypes.c_wchar_p, ctypes.c_wchar_p]
    user32.CreateWindowExW.argtypes += [ctypes.c_ulong] + [ctypes.c_int] * 4
    user32.CreateWindowExW.argtypes += [ctypes.c_void_p] * 4
    user32.DestroyWindow.argtypes = [ctypes.c_void_p]
    hwnd = user32.CreateWindowExW(0, "STATIC", "t", 0, 0, 0, 10, 10, None, None, None, None)
    assert hwnd
    try:
        assert branding.set_window_taskbar_identity(hwnd)
        store = ctypes.c_void_p()
        shell32 = ctypes.windll.shell32
        iid = branding._guid(branding._IID_IPROPERTYSTORE)
        assert (
            shell32.SHGetPropertyStoreForWindow(hwnd, ctypes.byref(iid), ctypes.byref(store)) == 0
        )
        vtable = ctypes.cast(
            ctypes.cast(store, ctypes.POINTER(ctypes.c_void_p))[0],
            ctypes.POINTER(ctypes.c_void_p),
        )
        get_value = ctypes.WINFUNCTYPE(
            ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p
        )(vtable[5])
        found = {}
        for pid in (5, 3):
            variant = branding._PropVariant()
            key = branding._PropertyKey(branding._guid(branding._AUMID_FMTID), pid)
            assert get_value(store, ctypes.byref(key), ctypes.byref(variant)) >= 0  # S_OK/S_FALSE
            found[pid] = ctypes.wstring_at(variant.value) if variant.vt == 31 else None
        ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vtable[2])(store)
        assert found[5] == branding.APP_USER_MODEL_ID
        assert found[3] == f"{branding.icon_path()},0"
    finally:
        user32.DestroyWindow(hwnd)


def test_relaunch_runs_the_owner_launcher_not_the_bare_venv(tmp_path: Path, monkeypatch) -> None:
    owner = tmp_path / "OwnerDev"
    python = owner / "current" / ".venv" / "Scripts" / "pythonw.exe"
    python.parent.mkdir(parents=True)
    python.write_bytes(b"")
    monkeypatch.setenv("PACKLAB_OWNERDEV_RUNTIME_ID", "r1")
    assert branding.relaunch_command(str(python)) is None  # no launcher: never a dead pin
    launcher = owner / "launcher" / "PackLab.exe"
    launcher.parent.mkdir()
    launcher.write_bytes(b"")
    assert branding.relaunch_command(str(python)) == f'"{launcher}"'
