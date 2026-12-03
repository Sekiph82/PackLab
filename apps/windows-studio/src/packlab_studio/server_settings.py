"""``server.json``: the server address, sign-in and ERP settings shared by the server pages."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path


def load_settings(root: Path) -> dict[str, str]:
    try:
        value = json.loads((Path(root) / "server.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: str(v) for k, v in value.items()} if isinstance(value, dict) else {}


def save_settings(root: Path, values: dict[str, str]) -> None:
    """Merge ``values`` in (keeps the other page's keys); a crash never leaves half a file."""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    merged = {**load_settings(root), **values}
    fd, tmp = tempfile.mkstemp(dir=root, prefix=".server-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(merged, handle)
        os.replace(tmp, root / "server.json")
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


__all__ = ["load_settings", "save_settings"]
