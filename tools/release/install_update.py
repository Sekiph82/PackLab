"""PL-0516: side-by-side install, atomic switch and one-step rollback for a Windows Studio install.

Generalizes the OwnerDev ``releases/`` + ``current``/``previous`` pattern
(``tools/dev/update_owner_dev_*.ps1``) into a hash-verified, testable tool:

    python -m tools.release.install_update manifest PAYLOAD_DIR --version V
    python -m tools.release.install_update stage INSTALL_ROOT PAYLOAD_DIR [--expect-manifest-sha256 HEX]
    python -m tools.release.install_update activate INSTALL_ROOT V
    python -m tools.release.install_update rollback INSTALL_ROOT
    python -m tools.release.install_update status INSTALL_ROOT

Layout under INSTALL_ROOT: ``releases/<V>/`` (immutable, each with ``install-manifest.json``
listing SHA-256 and size of every file) and ``state.json`` ``{"current", "previous"}``. A
launcher starts ``releases/<state.current>``. The switch is one ``os.replace`` of
``state.json``, so a crash leaves either the old or the new state, never a mix. Activate and
rollback re-verify the release they switch to. Only ``current`` and ``previous`` are kept.

This never builds, signs or downloads anything; signing and the real installer stay external
gates. Exit codes: 0 PASS, 1 verification failed, 2 refused precondition. Stdlib only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import uuid
from pathlib import Path
from typing import Any

MANIFEST = "install-manifest.json"
STATE = "state.json"
FORMAT = "packlab.install-manifest.v1"
_VERSION = re.compile(r"[0-9A-Za-z][0-9A-Za-z._+-]{0,127}\Z")


class InstallError(Exception):
    """A refused precondition; the install state was not changed."""


class VerificationError(Exception):
    """Release files do not match their manifest."""


def _sha256(path: Path) -> str:
    with open(path, "rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def _is_link(path: Path) -> bool:
    return path.is_symlink() or path.is_junction()


def _files(root: Path) -> list[Path]:
    if _is_link(root):
        raise InstallError(f"refusing a link: {root}")
    out = []
    for path in sorted(root.rglob("*")):
        if _is_link(path):
            raise InstallError(f"refusing a link: {path}")
        if path.is_file() and path.relative_to(root).as_posix() != MANIFEST:
            out.append(path)
    return out


def _version(value: str) -> str:
    if not _VERSION.match(value) or value in {".", ".."}:
        raise InstallError(f"unsafe version name: {value!r}")
    return value


def write_manifest(payload: Path, version: str) -> str:
    """Build side: record every payload file; returns the manifest SHA-256."""
    payload = Path(payload)
    files = {
        p.relative_to(payload).as_posix(): {"sha256": _sha256(p), "size": p.stat().st_size}
        for p in _files(payload)
    }
    raw = json.dumps(
        {"format": FORMAT, "version": _version(version), "files": files}, sort_keys=True, indent=1
    ).encode("utf-8")
    (payload / MANIFEST).write_bytes(raw + b"\n")
    return hashlib.sha256(raw + b"\n").hexdigest()


def verify(release: Path, expect_manifest_sha256: str | None = None) -> dict[str, Any]:
    release = Path(release)
    try:
        raw = (release / MANIFEST).read_bytes()
        manifest = json.loads(raw)
    except (OSError, ValueError) as error:
        raise VerificationError(f"unreadable manifest: {error}") from error
    if (
        expect_manifest_sha256 is not None
        and hashlib.sha256(raw).hexdigest() != expect_manifest_sha256.lower()
    ):
        raise VerificationError("manifest digest differs from the expected value")
    if not isinstance(manifest, dict) or manifest.get("format") != FORMAT:
        raise VerificationError("unknown manifest format")
    _version(str(manifest.get("version")))
    listed = manifest.get("files")
    if not isinstance(listed, dict):
        raise VerificationError("manifest lists no files")
    present = {p.relative_to(release).as_posix(): p for p in _files(release)}
    problems = [f"unlisted file: {rel}" for rel in sorted(set(present) - set(listed))]
    for rel, entry in sorted(listed.items()):
        path = present.get(rel)
        if path is None:
            problems.append(f"missing: {rel}")
        elif (
            not isinstance(entry, dict)
            or path.stat().st_size != entry.get("size")
            or _sha256(path) != entry.get("sha256")
        ):
            problems.append(f"content differs: {rel}")
    if problems:
        raise VerificationError("; ".join(problems))
    return manifest


def read_state(root: Path) -> dict[str, str | None]:
    path = Path(root) / STATE
    if not path.exists():
        return {"current": None, "previous": None}
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(state, dict):
            raise ValueError("not an object")
        values = {key: state.get(key) for key in ("current", "previous")}
        for value in values.values():
            if value is not None:
                if not isinstance(value, str):
                    raise ValueError(f"version is not a string: {value!r}")
                _version(value)
    except (OSError, ValueError, InstallError) as error:
        raise InstallError(f"corrupt {STATE}: {error}") from error
    return values


def _write_state(root: Path, current: str, previous: str | None) -> None:
    tmp = root / f".{STATE}.tmp-{uuid.uuid4().hex}"
    tmp.write_bytes(json.dumps({"current": current, "previous": previous}).encode() + b"\n")
    os.replace(tmp, root / STATE)


def stage(root: Path, payload: Path, expect_manifest_sha256: str | None = None) -> str:
    """Copy a payload side by side into ``releases/<version>``; returns the version."""
    root, payload = Path(root), Path(payload)
    version = _version(str(verify(payload, expect_manifest_sha256)["version"]))
    releases = root / "releases"
    target = releases / version
    if target.exists():
        raise InstallError(f"release already staged: {version}")
    releases.mkdir(parents=True, exist_ok=True)
    tmp = releases / f".stage-{uuid.uuid4().hex}"
    try:
        shutil.copytree(payload, tmp, symlinks=True)
        verify(tmp, expect_manifest_sha256)  # the copy is what will run
        os.replace(tmp, target)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return version


def activate(root: Path, version: str) -> list[str]:
    """Switch ``current`` to a staged release; returns releases that could not be pruned."""
    root = Path(root)
    release = root / "releases" / _version(version)
    if not release.is_dir():
        raise InstallError(f"release not staged: {version}")
    if verify(release).get("version") != version:
        raise VerificationError(f"release manifest version differs from directory {version}")
    state = read_state(root)
    if state["current"] == version:
        return []
    _write_state(root, version, state["current"])
    return _prune(root)


def rollback(root: Path) -> str:
    """Swap ``current`` and ``previous``; returns the version now current."""
    root = Path(root)
    state = read_state(root)
    previous = state["previous"]
    if not previous or not (root / "releases" / _version(previous)).is_dir():
        raise InstallError("no previous release to roll back to")
    if verify(root / "releases" / previous).get("version") != previous:
        raise VerificationError(f"release manifest version differs from directory {previous}")
    _write_state(root, previous, state["current"])
    return previous


def _prune(root: Path) -> list[str]:
    state = read_state(root)
    keep = {state["current"], state["previous"]}
    left = []
    for path in (root / "releases").iterdir():
        if path.name not in keep and not path.name.startswith("."):
            # ponytail: a release still running keeps locked files on Windows; retried next activate
            shutil.rmtree(path, ignore_errors=True)
            if path.exists():
                left.append(path.name)
    return left


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="install_update")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("manifest")
    p.add_argument("payload", type=Path)
    p.add_argument("--version", required=True)
    p = sub.add_parser("stage")
    p.add_argument("root", type=Path)
    p.add_argument("payload", type=Path)
    p.add_argument("--expect-manifest-sha256")
    p = sub.add_parser("activate")
    p.add_argument("root", type=Path)
    p.add_argument("version")
    for name in ("rollback", "status"):
        sub.add_parser(name).add_argument("root", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "manifest":
            print(f"MANIFEST_WRITTEN sha256={write_manifest(args.payload, args.version)}")
        elif args.command == "stage":
            print(f"STAGED {stage(args.root, args.payload, args.expect_manifest_sha256)}")
        elif args.command == "activate":
            left = activate(args.root, args.version)
            print(f"ACTIVE {args.version}" + (f" (not pruned: {', '.join(left)})" if left else ""))
        elif args.command == "rollback":
            print(f"ROLLED_BACK_TO {rollback(args.root)}")
        else:
            print(json.dumps(read_state(args.root), sort_keys=True))
    except InstallError as error:
        print(f"REFUSED: {error}", file=sys.stderr)
        return 2
    except VerificationError as error:
        print(f"VERIFY_FAILED: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
