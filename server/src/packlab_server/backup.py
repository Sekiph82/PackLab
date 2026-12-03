"""PL-0516: PackLab Server backup, verification and restore.

    python -m packlab_server.backup create DATA_DIR NEW_BACKUP_DIR
    python -m packlab_server.backup verify BACKUP_DIR [--expect-manifest-sha256 HEX]
    python -m packlab_server.backup restore BACKUP_DIR EMPTY_TARGET [--expect-manifest-sha256 HEX]

A backup is ``library.sqlite3`` (taken with the SQLite online backup API, so it is a consistent
snapshot while the server keeps running) plus every content-addressed file under ``objects/``,
and ``manifest.json`` with the SHA-256 and size of each file. The database is snapshotted
first: objects are immutable and never deleted, so every object the snapshot references is
already on disk when the object copy starts. In-progress resumable uploads are not backed up.

``restore`` verifies the backup, copies it into a sibling temp directory, verifies the copy,
then renames it into place; it refuses any target that exists and is not an empty directory,
so it can never overwrite a live data directory. The manifest digest catches corruption; a
deliberate rewrite of both a file and the manifest is caught only by passing the
``manifest_sha256`` recorded off-band at create time as ``--expect-manifest-sha256``.
Exit codes: 0 PASS, 1 verification failed, 2 refused precondition. Stdlib only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sqlite3
import sys
import time
import uuid
from pathlib import Path
from typing import Any

FORMAT = "packlab.server-backup.v1"
MANIFEST = "manifest.json"
DB_NAME = "library.sqlite3"
_OBJECT = re.compile(r"[0-9a-f]{64}\Z")
_ALLOWED = re.compile(r"(library\.sqlite3|objects/[0-9a-f]{2}/[0-9a-f]{2}/[0-9a-f]{64})\Z")
_SHA256 = re.compile(r"[0-9a-f]{64}\Z")


class BackupError(Exception):
    """A refused precondition: nothing was published at the destination."""


class VerificationError(Exception):
    """The backup does not match its manifest (or the manifest digest expected off-band)."""


def _file_sha256(path: Path) -> str:
    with open(path, "rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def _sibling_temp(path: Path) -> Path:
    return path.with_name(f".{path.name}.tmp-{uuid.uuid4().hex}")


def _refuse_links(root: Path) -> None:
    """No symlink or junction anywhere in the tree (directories included), nor the root."""
    for path in [root, *root.rglob("*")]:
        if path.is_symlink() or path.is_junction():
            raise VerificationError(f"refusing a link or junction: {path}")


def _free_target(path: Path) -> None:
    if path.is_symlink() or (path.exists() and (not path.is_dir() or any(path.iterdir()))):
        raise BackupError(f"target exists and is not an empty directory: {path}")


def create(data_dir: Path, backup_dir: Path) -> str:
    """Write a new backup of ``data_dir``; returns the manifest SHA-256 to record off-band."""
    data_dir, backup_dir = Path(data_dir), Path(backup_dir)
    source_db = data_dir / DB_NAME
    if not source_db.is_file():
        raise BackupError(f"not a PackLab Server data directory (no {DB_NAME}): {data_dir}")
    if backup_dir.exists():
        raise BackupError(f"backup destination already exists: {backup_dir}")
    stage = _sibling_temp(backup_dir)
    stage.mkdir(parents=True)
    try:
        src = sqlite3.connect(source_db)
        try:
            dst = sqlite3.connect(stage / DB_NAME)
            try:
                src.backup(dst)
                dst.execute("PRAGMA journal_mode=DELETE")  # one self-contained file, no -wal
            finally:
                dst.close()
        finally:
            src.close()
        files = {DB_NAME: _entry(stage / DB_NAME)}
        objects = data_dir / "objects"
        for path in sorted(objects.rglob("*")) if objects.is_dir() else []:
            if path.is_symlink() or path.is_junction():
                raise BackupError(f"refusing a link or junction in the object store: {path}")
            if not path.is_file() or not _OBJECT.match(path.name):
                continue  # directories and put_object temp files
            rel = path.relative_to(data_dir).as_posix()
            if not _ALLOWED.match(rel):
                continue
            target = stage / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
            entry = _entry(target)
            if entry["sha256"] != path.name:
                raise BackupError(f"object content does not match its address: {rel}")
            files[rel] = entry
        manifest = {"format": FORMAT, "created_at": time.time(), "files": files}
        raw = (json.dumps(manifest, sort_keys=True, indent=1) + "\n").encode("utf-8")
        (stage / MANIFEST).write_bytes(raw)  # bytes: the digest must not depend on newline mode
        verify(stage)
        os.replace(stage, backup_dir)
    except BaseException:
        shutil.rmtree(stage, ignore_errors=True)
        raise
    return hashlib.sha256(raw).hexdigest()


def _entry(path: Path) -> dict[str, Any]:
    return {"sha256": _file_sha256(path), "size": path.stat().st_size}


def verify(backup_dir: Path, expect_manifest_sha256: str | None = None) -> dict[str, Any]:
    """Raise ``VerificationError`` unless every file matches the manifest, nothing extra is
    present, the database passes ``integrity_check`` and every referenced asset is present."""
    backup_dir = Path(backup_dir)
    _refuse_links(backup_dir)
    try:
        raw = (backup_dir / MANIFEST).read_bytes()
        manifest = json.loads(raw)
    except (OSError, ValueError) as error:
        raise VerificationError(f"unreadable manifest: {error}") from error
    if expect_manifest_sha256 is not None:
        if hashlib.sha256(raw).hexdigest() != expect_manifest_sha256.lower():
            raise VerificationError("manifest digest differs from the expected value")
    if not isinstance(manifest, dict) or manifest.get("format") != FORMAT:
        raise VerificationError("unknown backup format")
    files = manifest.get("files")
    if not isinstance(files, dict) or DB_NAME not in files:
        raise VerificationError("manifest lists no database")
    problems = []
    for rel, entry in sorted(files.items()):
        if not isinstance(rel, str) or not _ALLOWED.match(rel):
            raise VerificationError(f"manifest names a disallowed path: {rel!r}")
        if (
            not isinstance(entry, dict)
            or not isinstance(entry.get("sha256"), str)
            or not _SHA256.match(entry["sha256"])
        ):
            raise VerificationError(f"malformed manifest entry: {rel}")
        path = backup_dir / rel
        if path.is_symlink() or not path.is_file():
            problems.append(f"missing: {rel}")
            continue
        if path.stat().st_size != entry.get("size") or _file_sha256(path) != entry["sha256"]:
            problems.append(f"content differs: {rel}")
        elif rel != DB_NAME and path.name != entry["sha256"]:
            problems.append(f"object address differs from its content: {rel}")
    for path in backup_dir.rglob("*"):
        rel = path.relative_to(backup_dir).as_posix()
        if (path.is_file() or path.is_symlink()) and rel != MANIFEST and rel not in files:
            problems.append(f"unlisted file: {rel}")
    if problems:
        raise VerificationError("; ".join(problems))
    db = sqlite3.connect(f"{(backup_dir / DB_NAME).resolve().as_uri()}?mode=ro", uri=True)
    try:
        check = db.execute("PRAGMA integrity_check").fetchone()[0]
        assets = {
            sha
            for (text,) in db.execute("SELECT assets FROM revisions")
            for sha in json.loads(text)
        }
        items = db.execute("SELECT COUNT(*) FROM items").fetchone()[0]
        feed = db.execute("SELECT COALESCE(MAX(seq), 0) FROM feed").fetchone()[0]
    except sqlite3.DatabaseError as error:
        raise VerificationError(f"database unreadable: {error}") from error
    finally:
        db.close()
    if check != "ok":
        raise VerificationError(f"database integrity_check: {check}")
    stored = {rel.rsplit("/", 1)[-1] for rel in files if rel != DB_NAME}
    if missing := sorted(assets - stored):
        raise VerificationError(f"revisions reference missing objects: {', '.join(missing)}")
    return {"items": items, "feed_high_watermark": feed, "objects": len(stored)}


def restore(backup_dir: Path, target: Path, expect_manifest_sha256: str | None = None) -> None:
    """Restore into ``target``, which must not exist or be an empty directory."""
    backup_dir, target = Path(backup_dir), Path(target)
    _free_target(target)
    verify(backup_dir, expect_manifest_sha256)
    stage = _sibling_temp(target)
    try:
        shutil.copytree(backup_dir, stage)
        verify(stage, expect_manifest_sha256)
        (stage / MANIFEST).unlink()
        (stage / "uploads").mkdir()
        _free_target(target)  # re-check: nothing appeared while we copied
        if target.exists():
            target.rmdir()
        os.replace(stage, target)
    except BaseException:
        shutil.rmtree(stage, ignore_errors=True)
        raise


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="packlab_server.backup")
    sub = parser.add_subparsers(dest="command", required=True)
    p_create = sub.add_parser("create")
    p_create.add_argument("data_dir", type=Path)
    p_create.add_argument("backup_dir", type=Path)
    for name in ("verify", "restore"):
        p = sub.add_parser(name)
        p.add_argument("backup_dir", type=Path)
        if name == "restore":
            p.add_argument("target", type=Path)
        p.add_argument("--expect-manifest-sha256")
    args = parser.parse_args(argv)
    try:
        if args.command == "create":
            print(f"BACKUP_CREATED manifest_sha256={create(args.data_dir, args.backup_dir)}")
        elif args.command == "verify":
            summary = verify(args.backup_dir, args.expect_manifest_sha256)
            print(f"BACKUP_VERIFIED {json.dumps(summary, sort_keys=True)}")
        else:
            restore(args.backup_dir, args.target, args.expect_manifest_sha256)
            print(f"BACKUP_RESTORED {args.target}")
    except BackupError as error:
        print(f"REFUSED: {error}", file=sys.stderr)
        return 2
    except VerificationError as error:
        print(f"VERIFY_FAILED: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
