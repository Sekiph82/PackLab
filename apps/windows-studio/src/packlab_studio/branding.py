"""Canonical PackLab Studio icon and Windows shell identity."""

from __future__ import annotations

import ctypes
import importlib.util
import os
import sys
import uuid
from pathlib import Path

from PySide6.QtGui import QIcon

from packlab_core.resource_paths import packlab_data_root

APP_USER_MODEL_ID = "PackLab.Studio"
ICON_RELATIVE_PATH = Path("apps/windows-studio/assets/branding/PackLab.ico")


def icon_path() -> Path:
    """Resolve the canonical icon in a source checkout or frozen bundle."""

    return packlab_data_root() / ICON_RELATIVE_PATH


def application_icon() -> QIcon:
    """Return the application icon, or an empty icon when an optional source icon is absent."""

    path = icon_path()
    return QIcon(str(path)) if path.is_file() else QIcon()


def set_windows_app_user_model_id() -> bool:
    """Set the stable Windows taskbar identity before QApplication is created."""

    if os.name != "nt":
        return False
    try:
        setter = ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID
        return setter(APP_USER_MODEL_ID) == 0
    except (AttributeError, OSError):
        return False


# System.AppUserModel.* property keys (propkey.h): ID 5, RelaunchCommand 2,
# RelaunchIconResource 3, RelaunchDisplayNameResource 4.
_AUMID_FMTID = uuid.UUID("9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3")
_IID_IPROPERTYSTORE = uuid.UUID("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99")
_VT_LPWSTR = 31


class _PropertyKey(ctypes.Structure):
    _fields_ = [("fmtid", ctypes.c_byte * 16), ("pid", ctypes.c_ulong)]


class _PropVariant(ctypes.Structure):
    _fields_ = [
        ("vt", ctypes.c_ushort),
        ("reserved", ctypes.c_ushort * 3),
        ("value", ctypes.c_void_p),
        ("padding", ctypes.c_void_p),
    ]


def _guid(value: uuid.UUID) -> ctypes.Array[ctypes.c_byte]:
    return (ctypes.c_byte * 16).from_buffer_copy(value.bytes_le)


def relaunch_command(executable: str | None = None) -> str | None:
    """What a pinned taskbar button runs: the owner launcher (it checks the runtime and
    starts PackLab through its bootstrap) or, in a source checkout, pythonw -m packlab_studio.
    None when neither would start PackLab."""

    python = Path(executable or sys.executable)
    for folder in python.parents:  # OwnerDev\current\.venv\Scripts\pythonw.exe
        launcher = folder / "launcher" / "PackLab.exe"
        if folder.name.lower() == "ownerdev" and launcher.is_file():
            return f'"{launcher}"'
    if os.environ.get("PACKLAB_OWNERDEV_RUNTIME_ID"):
        return None  # owner runtime without its launcher: the venv cannot import PackLab
    if importlib.util.find_spec("packlab_studio") is None:
        return None
    gui = python.with_name("pythonw.exe")
    return f'"{gui if gui.is_file() else python}" -m packlab_studio'


def set_window_taskbar_identity(hwnd: int, icon: Path | None = None) -> bool:
    """Give the window's taskbar button the PackLab identity and icon.

    The process is pythonw.exe: without these window properties Windows can show a
    generic or Python icon on the taskbar although the window itself has the PackLab icon.
    Documented shell API (SHGetPropertyStoreForWindow), no registry or taskbar database."""

    icon = icon_path() if icon is None else icon
    if os.name != "nt" or not hwnd or not icon.is_file():
        return False
    values = {5: APP_USER_MODEL_ID}
    command = relaunch_command()
    if command is not None:  # Windows honours the relaunch icon only with a command
        values.update({2: command, 3: f"{icon},0", 4: "PackLab Studio"})
    try:
        store = ctypes.c_void_p()
        shell32 = ctypes.windll.shell32
        shell32.SHGetPropertyStoreForWindow.argtypes = [
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_void_p),
        ]
        iid = _guid(_IID_IPROPERTYSTORE)
        if shell32.SHGetPropertyStoreForWindow(hwnd, ctypes.byref(iid), ctypes.byref(store)):
            return False
        vtable = ctypes.cast(
            ctypes.cast(store, ctypes.POINTER(ctypes.c_void_p))[0],
            ctypes.POINTER(ctypes.c_void_p),
        )
        set_value = ctypes.WINFUNCTYPE(
            ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p
        )(vtable[6])
        commit = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p)(vtable[7])
        release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vtable[2])
        ok = True
        try:
            for pid, text in values.items():
                key = _PropertyKey(_guid(_AUMID_FMTID), pid)
                buffer = ctypes.create_unicode_buffer(text)  # SetValue copies the string
                variant = _PropVariant(_VT_LPWSTR, (0, 0, 0), ctypes.addressof(buffer), None)
                ok = set_value(store, ctypes.byref(key), ctypes.byref(variant)) == 0 and ok
            ok = commit(store) == 0 and ok
        finally:
            release(store)
        return ok
    except (AttributeError, OSError):
        return False
