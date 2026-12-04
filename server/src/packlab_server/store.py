"""Central packaging library store: items, revisions, checkout locks, observations, change feed.

The server process is the single writer. Every mutation runs in one SQLite transaction that
also appends to the ordered change feed, so a client reading the feed by cursor never sees a
change that was not committed and never misses one.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import math
import os
import re
import shutil
import sqlite3
import tempfile
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from packlab_core.erp_contract import UNITS

from .object_store import MAX_SINGLE_PUT_BYTES, ObjectStoreError, S3ObjectStore

METRIC_STATUSES = frozenset({"METRIC_VERIFIED", "METRIC_UNVERIFIED", "DESIGN_NOMINAL"})
# METRIC_VERIFIED needs calibration/scale/uncertainty evidence on the revision (PL-0510);
# until that exists a release may not assert it.
RELEASABLE_METRIC_STATUSES = frozenset({"METRIC_UNVERIFIED", "DESIGN_NOMINAL"})
OBSERVATION_KINDS = frozenset({"inspection", "damage", "fit", "handling", "note"})
_SHA256_HEX = frozenset("0123456789abcdef")
# PL-0514 department records on the current released revision (production and QC)
PRODUCTION_KINDS = frozenset({"production_run", "line_setup", "note"})
PRODUCTION_STATUSES = frozenset({"planned", "running", "completed", "stopped"})
QC_RESULTS = frozenset({"pass", "fail", "hold"})
MEASUREMENT_UNITS = UNITS  # the ERP contract's units; a measurement always names its unit
MAX_NOTE_CHARS = 2000
MAX_MEASUREMENTS = 50
MAX_COUNT = 1_000_000_000
_NAME = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
# PL-0503 resumable uploads: large scans/meshes arrive in chunks that survive a lost connection
MAX_UPLOAD_BYTES = 8 * 1024**3
MAX_CHUNK_BYTES = 16 * 1024**2
UPLOAD_TTL_S = 24 * 3600.0  # since the last chunk
MAX_OPEN_UPLOADS = 256
MAX_OPEN_UPLOADS_PER_USER = 8
MAX_OPEN_BYTES_PER_USER = 16 * 1024**3

_SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    id TEXT PRIMARY KEY, kind TEXT NOT NULL, name TEXT NOT NULL, created_by TEXT NOT NULL,
    created_at REAL NOT NULL, version INTEGER NOT NULL, head_revision INTEGER NOT NULL,
    released_revision INTEGER);
CREATE TABLE IF NOT EXISTS revisions (
    item_id TEXT NOT NULL REFERENCES items(id), revision INTEGER NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('DRAFT', 'RELEASED')), payload TEXT NOT NULL,
    assets TEXT NOT NULL, metric_status TEXT, digest TEXT, author TEXT NOT NULL,
    updated_at REAL NOT NULL, released_by TEXT, released_at REAL,
    PRIMARY KEY (item_id, revision));
CREATE TABLE IF NOT EXISTS locks (
    item_id TEXT PRIMARY KEY REFERENCES items(id), holder TEXT NOT NULL, expires_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS observations (
    id TEXT PRIMARY KEY, item_id TEXT NOT NULL, revision INTEGER NOT NULL, kind TEXT NOT NULL,
    role TEXT NOT NULL, text TEXT NOT NULL, author TEXT NOT NULL, created_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS department_records (
    id TEXT PRIMARY KEY, item_id TEXT NOT NULL REFERENCES items(id), revision INTEGER NOT NULL,
    department TEXT NOT NULL, body TEXT NOT NULL, author TEXT NOT NULL, created_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS erp_outbox (
    seq INTEGER PRIMARY KEY AUTOINCREMENT, release_id TEXT NOT NULL UNIQUE,
    item_id TEXT NOT NULL REFERENCES items(id), revision INTEGER NOT NULL,
    approver TEXT NOT NULL, approver_name TEXT NOT NULL, released_at REAL NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending', 'delivered', 'failed', 'superseded')),
    attempts INTEGER NOT NULL, next_at REAL NOT NULL, last_error TEXT NOT NULL,
    erp_answer TEXT, UNIQUE (item_id, revision));
CREATE TABLE IF NOT EXISTS feed (
    seq INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL, event TEXT NOT NULL,
    item_id TEXT NOT NULL, version INTEGER NOT NULL, body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS idempotency (
    principal TEXT NOT NULL, key TEXT NOT NULL, request_digest TEXT NOT NULL,
    status INTEGER NOT NULL, response TEXT NOT NULL, PRIMARY KEY (principal, key));
"""


class StoreError(Exception):
    """A refused command. ``status`` is the HTTP status the API returns."""

    def __init__(self, status: int, code: str, detail: str = "") -> None:
        super().__init__(code)
        self.status = status
        self.code = code
        self.detail = detail


@dataclass(frozen=True, slots=True)
class Revision:
    item_id: str
    revision: int
    state: str
    payload: dict[str, Any]
    assets: list[str]
    metric_status: str | None
    digest: str | None
    author: str
    updated_at: float
    released_by: str | None
    released_at: float | None

    def as_dict(self) -> dict[str, Any]:
        return {
            "item_id": self.item_id,
            "revision": self.revision,
            "state": self.state,
            "payload": self.payload,
            "assets": self.assets,
            "metric_status": self.metric_status,
            "digest": self.digest,
            "author": self.author,
            "updated_at": self.updated_at,
            "released_by": self.released_by,
            "released_at": self.released_at,
        }


class LibraryStore:
    def __init__(
        self,
        root: Path,
        clock: Callable[[], float] = time.time,
        mirror: S3ObjectStore | None = None,
    ) -> None:
        self.root = Path(root)
        self.mirror = mirror  # PL-0503: private bucket every object is copied to
        # ponytail: one download from the bucket at a time (restores only); per digest if needed
        self._fetch_lock = threading.Lock()
        self.objects = self.root / "objects"
        self.objects.mkdir(parents=True, exist_ok=True)
        self.uploads = self.root / "uploads"
        self.uploads.mkdir(parents=True, exist_ok=True)
        self._uploads_lock = threading.Lock()
        # a fixed set of locks, picked by upload id: never grows, whatever ids clients send
        self._session_locks = [threading.Lock() for _ in range(64)]
        self._clock = clock
        # ponytail: one connection behind one lock = single writer; PostgreSQL if load demands.
        self._lock = threading.RLock()
        self._depth = 0  # nesting of _tx on the thread holding _lock
        self._db = sqlite3.connect(
            self.root / "library.sqlite3", check_same_thread=False, isolation_level=None
        )
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA foreign_keys=ON")
        self._db.executescript(_SCHEMA)

    def close(self) -> None:
        with self._lock:
            self._db.close()

    @contextmanager
    def _tx(self) -> Iterator[sqlite3.Connection]:
        """One transaction; nested use (a command inside ``idempotent``) joins the outer one."""
        with self._lock:
            if self._depth:
                self._depth += 1
                try:
                    yield self._db
                finally:
                    self._depth -= 1
                return
            self._db.execute("BEGIN IMMEDIATE")
            self._depth = 1
            try:
                yield self._db
            except BaseException:
                self._db.execute("ROLLBACK")
                raise
            else:
                try:
                    self._db.execute("COMMIT")
                except BaseException:
                    if self._db.in_transaction:  # never leave the connection inside a failed tx
                        self._db.execute("ROLLBACK")
                    raise
            finally:
                self._depth = 0

    # --- objects -------------------------------------------------------------------------
    def put_object(self, data: bytes) -> str:
        sha = hashlib.sha256(data).hexdigest()
        path = self._object_path(sha)
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=path.parent)
            try:
                with os.fdopen(fd, "wb") as handle:
                    handle.write(data)
                os.replace(tmp, path)
            except OSError:
                if not path.exists():  # same content may already be there (open by a reader)
                    raise
            finally:
                if os.path.exists(tmp):
                    os.unlink(tmp)
        self._mirror(sha)
        return sha

    def _mirror(self, sha: str) -> None:
        """Copy the stored object to the bucket before answering; a failure is retryable."""
        if self.mirror is None:
            return
        try:
            self.mirror.put_file(sha, self._object_path(sha))
        except (ObjectStoreError, OSError, http.client.HTTPException):
            raise StoreError(503, "object_store_unavailable") from None

    # --- resumable uploads (PL-0503) --------------------------------------------------------
    def begin_upload(self, user: str, sha: str, size: int) -> dict[str, Any]:
        """Open an upload of ``size`` bytes promised to hash to ``sha``; content the server
        already holds needs no upload. Open uploads are capped per user and in total."""
        if self._object_path(sha).is_file():
            self._mirror(sha)  # an earlier upload may have stopped before its bucket copy
            return {"upload_id": None, "already_stored": True, "sha256": sha}
        if type(size) is not int or not 0 < size <= MAX_UPLOAD_BYTES:
            raise StoreError(400, "upload_size_invalid")
        if self.mirror is not None and size > MAX_SINGLE_PUT_BYTES:
            raise StoreError(413, "upload_too_large_for_object_store")  # could never be mirrored
        with self._uploads_lock:  # sessions only: the library database is never held here
            open_sessions = self._sweep_uploads()
            mine = [meta for meta in open_sessions if meta.get("user") == user]
            if (
                len(open_sessions) >= MAX_OPEN_UPLOADS
                or len(mine) >= MAX_OPEN_UPLOADS_PER_USER
                or sum(int(meta["size"]) for meta in mine) + size > MAX_OPEN_BYTES_PER_USER
            ):
                raise StoreError(429, "too_many_open_uploads")
            upload_id = str(uuid.uuid4())
            folder = self.uploads / upload_id
            folder.mkdir()
            (folder / "data").write_bytes(b"")
            now = self._clock()
            meta = {"user": user, "sha256": sha, "size": size, "created": now, "touched": now}
            (folder / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
        return {
            "upload_id": upload_id,
            "already_stored": False,
            "received": 0,
            "max_chunk_bytes": MAX_CHUNK_BYTES,
        }

    def upload_status(self, user: str, upload_id: str) -> dict[str, Any]:
        with self._session_lock(upload_id):
            folder, meta = self._upload(user, upload_id)
            received = (folder / "data").stat().st_size
        return {"upload_id": upload_id, "received": received, "size": meta["size"]}

    def append_upload(self, user: str, upload_id: str, offset: int, chunk: bytes) -> dict[str, Any]:
        """Add ``chunk`` at ``offset``, which must be what the server has received so far (a
        retried chunk after a lost answer gets 409 with the true count, so the client resumes).
        The last chunk is checked against the promised SHA-256 before it becomes an object.
        Only this session is locked meanwhile; other uploads and the library keep going."""
        if not chunk or len(chunk) > MAX_CHUNK_BYTES:
            raise StoreError(400, "chunk_size_invalid")
        with self._session_lock(upload_id):
            folder, meta = self._upload(user, upload_id)
            data = folder / "data"
            received = data.stat().st_size
            if offset != received:
                raise StoreError(409, "upload_offset_mismatch", str(received))
            if received + len(chunk) > meta["size"]:
                raise StoreError(400, "upload_exceeds_declared_size")
            with data.open("ab") as handle:
                handle.write(chunk)
                handle.flush()
                os.fsync(handle.fileno())
            received += len(chunk)
            meta["touched"] = self._clock()  # expiry counts from the last chunk
            _replace_text(folder / "meta.json", json.dumps(meta))
            if received < meta["size"]:
                return {"upload_id": upload_id, "received": received, "complete": False}
            digest = hashlib.sha256()
            with data.open("rb") as handle:
                for block in iter(lambda: handle.read(1024 * 1024), b""):
                    digest.update(block)
            if digest.hexdigest() != meta["sha256"]:
                shutil.rmtree(folder, ignore_errors=True)
                raise StoreError(422, "upload_sha256_mismatch")
            target = self._object_path(meta["sha256"])
            if not target.exists():
                target.parent.mkdir(parents=True, exist_ok=True)
                try:
                    os.replace(data, target)
                except OSError:
                    if not target.exists():  # same content may have arrived meanwhile
                        raise
            shutil.rmtree(folder, ignore_errors=True)
            self._mirror(meta["sha256"])
        return {
            "upload_id": upload_id,
            "received": received,
            "complete": True,
            "sha256": meta["sha256"],
        }

    def _session_lock(self, upload_id: str) -> threading.Lock:
        digest = hashlib.sha256(upload_id.encode("utf-8", "replace")).digest()
        return self._session_locks[digest[0] % len(self._session_locks)]

    def _upload(self, user: str, upload_id: str) -> tuple[Path, dict[str, Any]]:
        try:
            if str(uuid.UUID(upload_id)) != upload_id:  # only the canonical form names a folder
                raise ValueError(upload_id)
            folder = self.uploads / upload_id
            meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
            touched = float(meta.get("touched", meta["created"]))
        except (ValueError, OSError, KeyError, TypeError):
            raise StoreError(404, "upload_not_found") from None
        if meta.get("user") != user:  # another person's upload looks like no upload
            raise StoreError(404, "upload_not_found")
        if self._clock() - touched > UPLOAD_TTL_S:
            shutil.rmtree(folder, ignore_errors=True)
            raise StoreError(404, "upload_not_found")
        return folder, meta

    def _sweep_uploads(self) -> list[dict[str, Any]]:
        """Remove uploads idle past the TTL; return the meta of those still open. A session
        whose lock is busy (a chunk is being written) is open by definition and skipped."""
        now = self._clock()
        alive: list[dict[str, Any]] = []
        for folder in self.uploads.iterdir():
            lock = self._session_lock(folder.name)
            if not lock.acquire(blocking=False):
                alive.append({"user": None, "size": 0})  # counts toward the total cap
                continue
            try:
                try:
                    meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
                    stale = now - float(meta.get("touched", meta["created"])) > UPLOAD_TTL_S
                except (OSError, ValueError, KeyError, TypeError):
                    # unreadable: stale only once the folder itself is old (never mid-write)
                    meta = {"user": None, "size": 0}
                    try:
                        stale = time.time() - folder.stat().st_mtime > UPLOAD_TTL_S
                    except OSError:
                        stale = True
                if stale:
                    shutil.rmtree(folder, ignore_errors=True)
                else:
                    alive.append(meta)
            finally:
                lock.release()
        return alive

    def object_path(self, sha: str) -> Path:
        path = self._object_path(sha)
        if not path.is_file() and self.mirror is not None:
            with self._fetch_lock:  # a second reader waits and then finds the file
                try:  # lost locally (e.g. restored from an older backup): the bucket has it
                    if not path.is_file():
                        self.mirror.fetch_to(sha, path)
                except (ObjectStoreError, OSError, http.client.HTTPException):
                    raise StoreError(503, "object_store_unavailable") from None
        if not path.is_file():
            raise StoreError(404, "object_not_found")
        return path

    def _object_path(self, sha: str) -> Path:
        if len(sha) != 64 or not set(sha) <= _SHA256_HEX:
            raise StoreError(400, "invalid_sha256")
        return self.objects / sha[:2] / sha[2:4] / sha

    # --- idempotency ---------------------------------------------------------------------
    def idempotent(
        self, principal: str, key: str, request: object, run: Callable[[], tuple[int, Any]]
    ) -> tuple[int, Any]:
        """Run a command once per (principal, key); replay the stored answer afterwards."""
        if not key or len(key) > 200:
            raise StoreError(400, "idempotency_key_required")
        digest = _digest(request)
        # The answer is stored in the same transaction as the command: a crash leaves both or
        # neither, so a retry either replays the answer or runs the command for the first time.
        with self._tx() as db:
            row = db.execute(
                "SELECT request_digest, status, response FROM idempotency "
                "WHERE principal=? AND key=?",
                (principal, key),
            ).fetchone()
            if row is not None:
                if row["request_digest"] != digest:
                    raise StoreError(422, "idempotency_key_reused")
                return int(row["status"]), json.loads(row["response"])
            status, body = run()
            db.execute(
                "INSERT INTO idempotency VALUES (?, ?, ?, ?, ?)",
                (principal, key, digest, status, json.dumps(body)),
            )
        return status, body

    # --- items and revisions -------------------------------------------------------------
    def create_item(
        self, user: str, kind: str, name: str, payload: dict[str, Any], assets: list[str]
    ) -> dict[str, Any]:
        if not kind.strip() or not name.strip():
            raise StoreError(400, "kind_and_name_required")
        self._check_assets(assets)
        item_id = str(uuid.uuid4())
        now = self._clock()
        with self._tx() as db:
            db.execute(
                "INSERT INTO items VALUES (?, ?, ?, ?, ?, 1, 1, NULL)",
                (item_id, kind, name, user, now),
            )
            db.execute(
                "INSERT INTO revisions VALUES (?, 1, 'DRAFT', ?, ?, NULL, NULL, ?, ?, NULL, NULL)",
                (item_id, json.dumps(payload), json.dumps(assets), user, now),
            )
            self._emit(db, "item.created", item_id, 1, {"kind": kind, "name": name})
        return self.get_item(item_id, include_drafts=True)

    def update_draft(
        self,
        user: str,
        item_id: str,
        expected_version: int,
        payload: dict[str, Any],
        assets: list[str],
    ) -> dict[str, Any]:
        self._check_assets(assets)
        now = self._clock()
        with self._tx() as db:
            item = self._item_for_write(db, item_id, expected_version, user)
            head = int(item["head_revision"])
            state = db.execute(
                "SELECT state FROM revisions WHERE item_id=? AND revision=?", (item_id, head)
            ).fetchone()["state"]
            if state == "RELEASED":
                head += 1
                db.execute(
                    "INSERT INTO revisions VALUES "
                    "(?, ?, 'DRAFT', ?, ?, NULL, NULL, ?, ?, NULL, NULL)",
                    (item_id, head, json.dumps(payload), json.dumps(assets), user, now),
                )
            else:
                db.execute(
                    "UPDATE revisions SET payload=?, assets=?, author=?, updated_at=? "
                    "WHERE item_id=? AND revision=?",
                    (json.dumps(payload), json.dumps(assets), user, now, item_id, head),
                )
            version = self._bump(db, item_id, head_revision=head)
            self._emit(db, "draft.updated", item_id, version, {"revision": head})
        return self.get_item(item_id, include_drafts=True)

    def release(
        self,
        user: str,
        item_id: str,
        expected_version: int,
        metric_status: str,
        approver_name: str = "",
    ) -> dict[str, Any]:
        """Release the head draft. A payload with ``erp_spec`` (contract ``spec_content``) is
        queued, in the same transaction, for the server's ERP publisher (PL-0514)."""
        if len(approver_name) > 200:
            raise StoreError(400, "approver_name_too_long")
        if metric_status not in METRIC_STATUSES:
            raise StoreError(400, "metric_status_invalid", ", ".join(sorted(METRIC_STATUSES)))
        if metric_status not in RELEASABLE_METRIC_STATUSES:
            raise StoreError(409, "metric_verified_needs_evidence", "not supported before PL-0510")
        now = self._clock()
        with self._tx() as db:
            item = self._item_for_write(db, item_id, expected_version, user)
            head = int(item["head_revision"])
            row = db.execute(
                "SELECT state, payload, assets FROM revisions WHERE item_id=? AND revision=?",
                (item_id, head),
            ).fetchone()
            if row["state"] != "DRAFT":
                raise StoreError(409, "nothing_to_release")
            _check_erp_spec(json.loads(row["payload"]), metric_status)
            digest = _digest(
                {
                    "item_id": item_id,
                    "revision": head,
                    "payload": json.loads(row["payload"]),
                    "assets": json.loads(row["assets"]),
                    "metric_status": metric_status,
                }
            )
            db.execute(
                "UPDATE revisions SET state='RELEASED', metric_status=?, digest=?, "
                "released_by=?, released_at=? WHERE item_id=? AND revision=?",
                (metric_status, digest, user, now, item_id, head),
            )
            version = self._bump(db, item_id, released_revision=head)
            db.execute("DELETE FROM locks WHERE item_id=?", (item_id,))
            if "erp_spec" in json.loads(row["payload"]):
                db.execute(
                    "INSERT INTO erp_outbox (release_id, item_id, revision, approver, "
                    "approver_name, released_at, status, attempts, next_at, last_error) "
                    "VALUES (?, ?, ?, ?, ?, ?, 'pending', 0, ?, '')",
                    (str(uuid.uuid4()), item_id, head, user, approver_name.strip(), now, now),
                )
            self._emit(
                db,
                "revision.released",
                item_id,
                version,
                {"revision": head, "digest": digest, "metric_status": metric_status},
            )
        return self.get_item(item_id, include_drafts=True)

    def checkout(self, user: str, item_id: str, ttl_s: float = 8 * 3600) -> dict[str, Any]:
        now = self._clock()
        with self._tx() as db:
            item = self._item_row(db, item_id)
            lock = self._live_lock(db, item_id, now)
            if lock is not None and lock["holder"] != user:
                raise StoreError(423, "checked_out_by_other", lock["holder"])
            db.execute(
                "INSERT OR REPLACE INTO locks VALUES (?, ?, ?)", (item_id, user, now + ttl_s)
            )
            self._emit(db, "item.checked_out", item_id, int(item["version"]), {"holder": user})
        return {"item_id": item_id, "holder": user, "expires_at": now + ttl_s}

    def checkin(self, user: str, item_id: str, force: bool = False) -> None:
        now = self._clock()
        with self._tx() as db:
            item = self._item_row(db, item_id)
            lock = self._live_lock(db, item_id, now)
            if lock is not None and lock["holder"] != user and not force:
                raise StoreError(423, "checked_out_by_other", lock["holder"])
            db.execute("DELETE FROM locks WHERE item_id=?", (item_id,))
            self._emit(db, "item.checked_in", item_id, int(item["version"]), {"by": user})

    def add_observation(
        self, user: str, role: str, item_id: str, revision: int, kind: str, text: str
    ) -> dict[str, Any]:
        if kind not in OBSERVATION_KINDS:
            raise StoreError(400, "observation_kind_invalid", ", ".join(sorted(OBSERVATION_KINDS)))
        if not text.strip():
            raise StoreError(400, "observation_text_required")
        now = self._clock()
        obs_id = str(uuid.uuid4())
        with self._tx() as db:
            item = self._item_row(db, item_id)
            if item["released_revision"] is None:
                raise StoreError(404, "item_not_found")  # drafts do not exist for observers
            row = db.execute(
                "SELECT state FROM revisions WHERE item_id=? AND revision=?", (item_id, revision)
            ).fetchone()
            if row is None or row["state"] != "RELEASED":
                raise StoreError(409, "observations_need_a_released_revision")
            db.execute(
                "INSERT INTO observations VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (obs_id, item_id, revision, kind, role, text, user, now),
            )
            self._emit(
                db,
                "observation.added",
                item_id,
                int(item["version"]),
                {"id": obs_id, "revision": revision, "kind": kind, "role": role},
            )
        return {
            "id": obs_id,
            "item_id": item_id,
            "revision": revision,
            "kind": kind,
            "role": role,
            "text": text,
            "author": user,
            "created_at": now,
        }

    def add_department_record(
        self, user: str, department: str, item_id: str, revision: int, body: dict[str, Any]
    ) -> dict[str, Any]:
        """Append a production or QC record to the item's current released revision. The caller
        has already checked the department role; records are never edited or deleted."""
        now = self._clock()
        record_id = str(uuid.uuid4())
        with self._tx() as db:
            item = self._item_row(db, item_id)
            if item["released_revision"] is None:
                raise StoreError(404, "item_not_found")  # drafts do not exist for departments
            if revision != int(item["released_revision"]):
                raise StoreError(
                    409, "revision_not_the_released_one", f"released {item['released_revision']}"
                )
            clean = _department_body(department, body)  # after the item: 404/409 come first
            db.execute(
                "INSERT INTO department_records VALUES (?, ?, ?, ?, ?, ?, ?)",
                (record_id, item_id, revision, department, json.dumps(clean), user, now),
            )
            summary = {k: clean[k] for k in ("kind", "status", "result") if k in clean}
            self._emit(
                db,
                "department_record.added",
                item_id,
                int(item["version"]),
                {"id": record_id, "revision": revision, "department": department, **summary},
            )
        return {
            "id": record_id,
            "item_id": item_id,
            "revision": revision,
            "department": department,
            "body": clean,
            "author": user,
            "created_at": now,
        }

    # --- ERP outbox (PL-0514): filled by release, drained by erp_publisher ---------------
    def outbox_due(self, now: float, limit: int = 20) -> list[dict[str, Any]]:
        """Pending deliveries due now, oldest first, each with its released revision. A
        revision waits while an earlier revision of the same item is still pending (even one
        backing off or claimed), so ERP never receives an item's revisions out of order. A
        failed earlier revision does not block; it is superseded once a later one is
        delivered."""
        with self._lock:
            rows = self._db.execute(
                "SELECT o.*, r.payload, r.assets, r.metric_status FROM erp_outbox o "
                "JOIN revisions r ON r.item_id=o.item_id AND r.revision=o.revision "
                "WHERE o.status='pending' AND o.next_at<=? AND NOT EXISTS ("
                "SELECT 1 FROM erp_outbox p WHERE p.item_id=o.item_id "
                "AND p.revision<o.revision AND p.status='pending') ORDER BY o.seq LIMIT ?",
                (now, limit),
            ).fetchall()
        return [
            {**dict(r), "payload": json.loads(r["payload"]), "assets": json.loads(r["assets"])}
            for r in rows
        ]

    def outbox_mark(
        self,
        release_id: str,
        status: str,
        *,
        next_at: float = 0.0,
        error: str = "",
        erp_answer: object = None,
    ) -> None:
        """Record the outcome of a send. Only a pending entry changes: one superseded meanwhile
        (a newer revision was delivered) stays superseded, whatever this send's outcome."""
        with self._tx() as db:
            changed = db.execute(
                "UPDATE erp_outbox SET status=?, attempts=attempts+1, next_at=?, last_error=?, "
                "erp_answer=? WHERE release_id=? AND status='pending'",
                (
                    status,
                    next_at,
                    error[:500],
                    None if erp_answer is None else json.dumps(erp_answer),
                    release_id,
                ),
            ).rowcount
            if status == "delivered" and changed == 1:  # older revisions are never sent
                db.execute(
                    "UPDATE erp_outbox SET status='superseded' WHERE status IN "
                    "('pending', 'failed') "
                    "AND item_id=(SELECT item_id FROM erp_outbox WHERE release_id=?) "
                    "AND revision<(SELECT revision FROM erp_outbox WHERE release_id=?)",
                    (release_id, release_id),
                )

    def outbox_claim(self, release_id: str, now: float, lease_s: float) -> bool:
        """Take a due entry for ``lease_s``; False when another publisher (the server thread or
        the command line) has it. A publisher that dies mid-send loses the lease, not the entry."""
        with self._tx() as db:
            return (
                db.execute(
                    "UPDATE erp_outbox SET next_at=? WHERE release_id=? AND status='pending' "
                    "AND next_at<=?",
                    (now + lease_s, release_id, now),
                ).rowcount
                == 1
            )

    def outbox_last_delivered(self, item_id: str, before_revision: int) -> str | None:
        """The ERP release id of the item's latest earlier revision ERP holds (supersedes)."""
        with self._lock:
            row = self._db.execute(
                "SELECT release_id FROM erp_outbox WHERE item_id=? AND revision<? "
                "AND status='delivered' ORDER BY revision DESC LIMIT 1",
                (item_id, before_revision),
            ).fetchone()
        return None if row is None else str(row["release_id"])

    def outbox(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT seq, release_id, item_id, revision, status, attempts, next_at, "
                "last_error, erp_answer FROM erp_outbox ORDER BY seq"
            ).fetchall()
        return [dict(r) for r in rows]

    def outbox_requeue_failed(self) -> int:
        """Operator action once a refused release's cause is fixed (e.g. ERP master data). A
        failed revision whose item already has a later revision pending (perhaps in flight) or
        delivered stays failed: it must never reach ERP after the newer one."""
        with self._tx() as db:
            return int(
                db.execute(
                    "UPDATE erp_outbox SET status='pending', next_at=0 WHERE status='failed' "
                    "AND NOT EXISTS (SELECT 1 FROM erp_outbox l WHERE "
                    "l.item_id=erp_outbox.item_id AND l.revision>erp_outbox.revision "
                    "AND l.status IN ('pending', 'delivered'))"
                ).rowcount
            )

    # --- reads ---------------------------------------------------------------------------
    def list_items(self, include_drafts: bool) -> list[dict[str, Any]]:
        with self._lock:
            ids = [
                r["id"]
                for r in self._db.execute(
                    "SELECT id FROM items"
                    + ("" if include_drafts else " WHERE released_revision IS NOT NULL")
                    + " ORDER BY name, id"
                )
            ]
        return [self.get_item(i, include_drafts) for i in ids]

    def get_item(self, item_id: str, include_drafts: bool) -> dict[str, Any]:
        with self._lock:
            item = self._item_row(self._db, item_id)
            if not include_drafts and item["released_revision"] is None:
                raise StoreError(404, "item_not_found")
            rows = self._db.execute(
                "SELECT * FROM revisions WHERE item_id=?"
                + ("" if include_drafts else " AND state='RELEASED'")
                + " ORDER BY revision",
                (item_id,),
            ).fetchall()
            lock = self._live_lock(self._db, item_id, self._clock())
            observations = self._db.execute(
                "SELECT * FROM observations WHERE item_id=? ORDER BY created_at, id", (item_id,)
            ).fetchall()
            records = self._db.execute(
                "SELECT * FROM department_records WHERE item_id=? ORDER BY created_at, id",
                (item_id,),
            ).fetchall()
        return {
            "id": item["id"],
            "kind": item["kind"],
            "name": item["name"],
            "created_by": item["created_by"],
            "created_at": item["created_at"],
            "version": item["version"] if include_drafts else None,
            "head_revision": item["head_revision"] if include_drafts else None,
            "released_revision": item["released_revision"],
            "checked_out_by": None if lock is None or not include_drafts else lock["holder"],
            "revisions": [_revision(r).as_dict() for r in rows],
            "observations": [dict(o) for o in observations],
            "department_records": [{**dict(r), "body": json.loads(r["body"])} for r in records],
        }

    def feed(self, after: int, limit: int = 500) -> dict[str, Any]:
        limit = max(1, min(limit, 1000))
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM feed WHERE seq > ? ORDER BY seq LIMIT ?", (after, limit)
            ).fetchall()
            last = self._db.execute("SELECT COALESCE(MAX(seq), 0) FROM feed").fetchone()[0]
        events = [
            {
                "seq": r["seq"],
                "at": r["at"],
                "event": r["event"],
                "item_id": r["item_id"],
                "version": r["version"],
                "body": json.loads(r["body"]),
            }
            for r in rows
        ]
        cursor = events[-1]["seq"] if events else max(after, 0)
        # high_watermark lets a client see a cursor beyond the end (server data restored)
        return {
            "events": events,
            "cursor": cursor,
            "has_more": cursor < last,
            "high_watermark": last,
        }

    def object_visible(self, sha: str, include_drafts: bool) -> bool:
        """An object is readable only through a revision the caller may see."""
        self._object_path(sha)
        with self._lock:
            row = self._db.execute(
                "SELECT 1 FROM revisions WHERE assets LIKE ?"
                + ("" if include_drafts else " AND state='RELEASED'")
                + " LIMIT 1",
                (f'%"{sha}"%',),
            ).fetchone()
        return row is not None

    # --- helpers -------------------------------------------------------------------------
    def prefetch(self, assets: object) -> None:
        """Bring assets lost locally back from the bucket BEFORE a command takes the library
        lock (the check inside it is local only); unknown digests are left to that check."""
        if self.mirror is None or not isinstance(assets, list):
            return
        for sha in assets:
            if isinstance(sha, str):
                try:
                    self.object_path(sha)
                except StoreError as error:
                    if error.status == 503:  # bucket down: retryable, not "not found"
                        raise

    def _check_assets(self, assets: list[str]) -> None:
        for sha in assets:  # local only: may run under the library lock (see prefetch)
            if not self._object_path(sha).is_file():
                raise StoreError(404, "object_not_found")

    def _item_row(self, db: sqlite3.Connection, item_id: str) -> sqlite3.Row:
        row = db.execute("SELECT * FROM items WHERE id=?", (item_id,)).fetchone()
        if row is None:
            raise StoreError(404, "item_not_found")
        return row

    def _item_for_write(
        self, db: sqlite3.Connection, item_id: str, expected_version: int, user: str
    ) -> sqlite3.Row:
        item = self._item_row(db, item_id)
        if int(item["version"]) != expected_version:
            raise StoreError(409, "version_conflict", f"current version {item['version']}")
        lock = self._live_lock(db, item_id, self._clock())
        if lock is not None and lock["holder"] != user:
            raise StoreError(423, "checked_out_by_other", lock["holder"])
        return item

    def _live_lock(self, db: sqlite3.Connection, item_id: str, now: float) -> sqlite3.Row | None:
        row = db.execute("SELECT * FROM locks WHERE item_id=?", (item_id,)).fetchone()
        return row if row is not None and float(row["expires_at"]) > now else None

    def _bump(self, db: sqlite3.Connection, item_id: str, **fields: int) -> int:
        sets = "".join(f", {name}=?" for name in fields)
        db.execute(
            f"UPDATE items SET version=version+1{sets} WHERE id=?", (*fields.values(), item_id)
        )
        return int(db.execute("SELECT version FROM items WHERE id=?", (item_id,)).fetchone()[0])

    def _emit(
        self, db: sqlite3.Connection, event: str, item_id: str, version: int, body: object
    ) -> None:
        db.execute(
            "INSERT INTO feed (at, event, item_id, version, body) VALUES (?, ?, ?, ?, ?)",
            (self._clock(), event, item_id, version, json.dumps(body)),
        )


def _revision(row: sqlite3.Row) -> Revision:
    return Revision(
        item_id=row["item_id"],
        revision=int(row["revision"]),
        state=row["state"],
        payload=json.loads(row["payload"]),
        assets=json.loads(row["assets"]),
        metric_status=row["metric_status"],
        digest=row["digest"],
        author=row["author"],
        updated_at=float(row["updated_at"]),
        released_by=row["released_by"],
        released_at=row["released_at"],
    )


def _check_erp_spec(payload: dict[str, Any], metric_status: str) -> None:
    """The ERP part of a release must not claim more than the revision: metric_verified
    geometry needs a METRIC_VERIFIED revision, which needs PL-0510 evidence first."""
    if "erp_spec" not in payload:
        return
    spec = payload["erp_spec"]
    dims = spec.get("dimensions") if isinstance(spec, dict) else None
    if not isinstance(dims, list) or not dims or not all(isinstance(d, dict) for d in dims):
        raise StoreError(422, "erp_spec_invalid", "erp_spec needs contract dimensions")
    claims = [
        str(d.get("name"))
        for d in dims
        if isinstance(d.get("evidence"), dict)
        and d["evidence"].get("scale_state") == "metric_verified"
    ]
    if claims and metric_status != "METRIC_VERIFIED":
        raise StoreError(409, "erp_spec_claims_metric_verified", ", ".join(claims)[:500])


def _text(body: dict[str, Any], key: str, required: bool, limit: int) -> str | None:
    value = body.get(key)
    if value is None and not required:
        return None
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise StoreError(400, f"{key}_invalid", f"text of 1..{limit} characters")
    return value


def _count(body: dict[str, Any], key: str) -> int | None:
    value = body.get(key)
    if value is None:
        return None
    if type(value) is not int or not 0 <= value <= MAX_COUNT:
        raise StoreError(400, f"{key}_invalid", f"a whole number 0..{MAX_COUNT}")
    return value


def _choice(body: dict[str, Any], key: str, allowed: frozenset[str]) -> str:
    value = body.get(key)
    if value not in allowed:
        raise StoreError(400, f"{key}_invalid", ", ".join(sorted(allowed)))
    return str(value)


def _department_body(department: str, body: dict[str, Any]) -> dict[str, Any]:
    """Only known fields, each checked; anything else is refused rather than stored."""
    clean: dict[str, Any]
    if department == "production":
        clean = {
            "kind": _choice(body, "kind", PRODUCTION_KINDS),
            "status": _choice(body, "status", PRODUCTION_STATUSES),
            "quantity_pcs": _count(body, "quantity_pcs"),
            "line": _text(body, "line", False, 100),
            "note": _text(body, "note", False, MAX_NOTE_CHARS),
        }
    elif department == "qc":
        clean = {
            "result": _choice(body, "result", QC_RESULTS),
            "measurements": _measurements(body.get("measurements", [])),
            "sample_size": _count(body, "sample_size"),
            # a fail or hold says why
            "note": _text(body, "note", body.get("result") != "pass", MAX_NOTE_CHARS),
        }
    else:  # pragma: no cover - routes only pass known departments
        raise StoreError(404, "not_found")
    extra = sorted(set(body) - set(clean))
    if extra:
        raise StoreError(400, "unknown_fields", ", ".join(extra)[:200])
    return {k: v for k, v in clean.items() if v is not None}


def _measurements(value: object) -> list[dict[str, Any]]:
    if not isinstance(value, list) or len(value) > MAX_MEASUREMENTS:
        raise StoreError(400, "measurements_invalid", f"a list of up to {MAX_MEASUREMENTS}")
    out = []
    for m in value:
        if not isinstance(m, dict) or set(m) != {"name", "value", "unit"}:
            raise StoreError(400, "measurements_invalid", "each needs name, value and unit")
        number = m["value"]
        if (
            not isinstance(m["name"], str)
            or not _NAME.fullmatch(m["name"])
            or isinstance(number, bool)
            or not isinstance(number, (int, float))
            or not math.isfinite(number)
            or m["unit"] not in MEASUREMENT_UNITS
        ):
            raise StoreError(400, "measurements_invalid", "name a-z0-9_, finite value, ERP unit")
        out.append({"name": m["name"], "value": number, "unit": m["unit"]})
    return out


def _digest(value: object) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    ).hexdigest()


__all__ = ["METRIC_STATUSES", "OBSERVATION_KINDS", "LibraryStore", "Revision", "StoreError"]


def _replace_text(path: Path, text: str) -> None:
    """Write a whole file at once: a reader sees the old or the new text, never half."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
