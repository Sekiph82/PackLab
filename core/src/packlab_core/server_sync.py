"""Desktop side of the PackLab Server (PL-0505): a client, a local cache and a command queue.

The desktop never writes the server's data directly. Changes wait in a durable queue on
disk (one JSON file per command, each with its own Idempotency-Key, so a resend after a lost
answer is applied once) and go out in order when the server is reachable. Reading follows the
server's ordered change feed from a stored cursor, so a desktop that was offline catches up
on reconnect. One sync process per cache folder at a time (lock file).

The cache is separate from local project storage: it only mirrors what the server holds.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .erp_client import _NO_REDIRECT_OPENER, _check_url

CHUNK_BYTES = 8 * 1024 * 1024
STALE_LOCK_S = 3600.0
_RETRY_STATUSES = frozenset({401, 408, 425, 429})  # wait and resend, never drop


class ServerError(Exception):
    def __init__(self, status: int, code: str, detail: str = "") -> None:
        super().__init__(f"server_{status}_{code}: {detail}"[:300])
        self.status, self.code, self.detail = status, code, detail


class PackLabServerClient:
    def __init__(
        self,
        base_url: str,
        token: Callable[[], str],
        *,
        timeout_s: float = 60.0,
        allow_loopback_http: bool = False,
    ) -> None:
        self.base_url = _check_url(base_url.rstrip("/"), allow_loopback_http=allow_loopback_http)
        self._token = token
        self._timeout = timeout_s

    def call(
        self,
        method: str,
        path: str,
        body: object = None,
        *,
        key: str | None = None,
        raw: bytes | None = None,
    ) -> tuple[int, Any]:
        headers = {"Authorization": "Bearer " + self._token(), "Accept": "application/json"}
        data = raw
        if body is not None:
            data = json.dumps(body, separators=(",", ":")).encode("utf-8")
            headers["Content-Type"] = "application/json"
        elif raw is not None:
            headers["Content-Type"] = "application/octet-stream"
        if key:
            headers["Idempotency-Key"] = key
        request = urllib.request.Request(
            self.base_url + path, data=data, method=method, headers=headers
        )
        try:
            with _NO_REDIRECT_OPENER(request, timeout=self._timeout) as answer:
                status, payload = answer.status, answer.read()
        except urllib.error.HTTPError as error:
            status, payload = error.code, error.read()
        except (urllib.error.URLError, OSError, TimeoutError) as error:
            raise ServerError(0, "unreachable", str(error)) from error
        try:
            parsed: Any = json.loads(payload) if payload else None
        except ValueError:
            parsed = payload  # an object download
        if 200 <= status < 300:
            return status, parsed
        envelope = parsed.get("error", {}) if isinstance(parsed, dict) else {}
        raise ServerError(
            status, str(envelope.get("code", "http_error")), str(envelope.get("detail", ""))
        )

    def feed(self, after: int, limit: int = 500) -> dict[str, Any]:
        return self.call("GET", f"/v1/feed?after={int(after)}&limit={int(limit)}")[1]

    def item(self, item_id: str) -> dict[str, Any]:
        return self.call("GET", f"/v1/items/{urllib.parse.quote(item_id, safe='')}")[1]

    def object_bytes(self, sha: str) -> bytes:
        data = self.call("GET", f"/v1/objects/{sha}")[1]
        if not isinstance(data, bytes) or hashlib.sha256(data).hexdigest() != sha:
            raise ServerError(200, "object_digest_mismatch")
        return data

    def upload(self, path: Path) -> str:
        """Send a file with the resumable upload (PL-0503); returns its SHA-256."""
        source = Path(path)
        digest = hashlib.sha256()
        with source.open("rb") as handle:
            for block in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(block)
        sha, size = digest.hexdigest(), source.stat().st_size
        session = self.call("POST", "/v1/uploads", {"sha256": sha, "size": size})[1]
        if session.get("already_stored"):
            return sha
        upload = f"/v1/uploads/{session['upload_id']}"
        chunk_size = min(CHUNK_BYTES, int(session.get("max_chunk_bytes", CHUNK_BYTES)))
        offset = 0
        with source.open("rb") as handle:
            while offset < size:
                handle.seek(offset)
                chunk = handle.read(chunk_size)
                try:
                    answer = self.call("PUT", f"{upload}?offset={offset}", raw=chunk)[1]
                except ServerError as error:
                    if error.code != "upload_offset_mismatch":
                        raise
                    offset = int(self.call("GET", upload)[1]["received"])  # resume
                    continue
                offset = int(answer["received"])
        return sha


@dataclass(frozen=True, slots=True)
class FlushReport:
    sent: int
    failed: int  # refused by the server: kept in queue/failed for the user to look at
    waiting: int  # still queued (server unreachable or asked to retry)


class SyncAgent:
    """Cache, queue and cursor in one folder, used by one sync process at a time."""

    def __init__(self, client: PackLabServerClient, root: Path) -> None:
        self.client = client
        self.root = Path(root)
        self.items = self.root / "items"
        self.queue = self.root / "queue"
        self.failed = self.queue / "failed"
        for folder in (self.items, self.failed):
            folder.mkdir(parents=True, exist_ok=True)

    # --- writing: durable queue --------------------------------------------------------------
    def enqueue(self, method: str, path: str, body: Mapping[str, Any]) -> str:
        """Queue a server command; it survives restarts and is sent once by ``flush``."""
        key = str(uuid.uuid4())
        name = f"{time.time_ns():020d}-{key}.json"
        _write_json(
            self.queue / name, {"method": method, "path": path, "body": dict(body), "key": key}
        )
        return key

    def pending(self) -> list[dict[str, Any]]:
        return [
            json.loads(p.read_text(encoding="utf-8")) for p in sorted(self.queue.glob("*.json"))
        ]

    def flush(self) -> FlushReport:
        sent = failed = 0
        with _SingleWriter(self.root / "sync.lock"):
            for path in sorted(self.queue.glob("*.json")):
                command = json.loads(path.read_text(encoding="utf-8"))
                try:
                    self.client.call(
                        command["method"], command["path"], command["body"], key=command["key"]
                    )
                except ServerError as error:
                    if error.status == 0 or error.status >= 500 or error.status in _RETRY_STATUSES:
                        break  # keep order: everything after it waits too
                    command["refused"] = {
                        "status": error.status,
                        "code": error.code,
                        "detail": error.detail,
                    }
                    _write_json(self.failed / path.name, command)
                    path.unlink()
                    failed += 1
                    continue
                path.unlink()
                sent += 1
        return FlushReport(sent, failed, len(list(self.queue.glob("*.json"))))

    # --- reading: follow the feed -------------------------------------------------------------
    @property
    def cursor(self) -> int:
        path = self.root / "cursor.json"
        return int(json.loads(path.read_text(encoding="utf-8"))["after"]) if path.exists() else 0

    def catch_up(self, max_pages: int = 1000) -> int:
        """Refresh every cached item the feed names since the stored cursor; returns how many."""
        refreshed = 0
        with _SingleWriter(self.root / "sync.lock"):
            after = self.cursor
            for _ in range(max_pages):
                page = self.client.feed(after)
                for item_id in dict.fromkeys(
                    e["item_id"] for e in page["events"] if e.get("item_id")
                ):
                    self._refresh(str(item_id))
                    refreshed += 1
                after = int(page["cursor"])
                _write_json(self.root / "cursor.json", {"after": after})  # after the items
                if not page.get("has_more"):
                    break
        return refreshed

    def cached_item(self, item_id: str) -> dict[str, Any] | None:
        path = self.items / f"{_safe(item_id)}.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None

    def cached_items(self) -> list[dict[str, Any]]:
        return [
            json.loads(p.read_text(encoding="utf-8")) for p in sorted(self.items.glob("*.json"))
        ]

    def _refresh(self, item_id: str) -> None:
        path = self.items / f"{_safe(item_id)}.json"
        try:
            _write_json(path, self.client.item(item_id))
        except ServerError as error:
            if error.status != 404:  # 404: gone or not visible to this role any more
                raise
            path.unlink(missing_ok=True)


def _safe(item_id: str) -> str:
    value = str(uuid.UUID(item_id))  # server item ids are UUIDs: nothing else names a file
    return value


def _write_json(path: Path, value: object) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(value, handle, sort_keys=True)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


class _SingleWriter:
    def __init__(self, lock: Path) -> None:
        self.lock = lock

    def __enter__(self) -> None:
        try:
            fd = os.open(self.lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            try:
                fresh = time.time() - self.lock.stat().st_mtime < STALE_LOCK_S
            except FileNotFoundError:
                fresh = False
            if fresh:
                raise ServerError(0, "sync_already_running") from None
            self.lock.unlink(missing_ok=True)  # left by a crashed process
            fd = os.open(self.lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)

    def __exit__(self, *_exc: object) -> None:
        self.lock.unlink(missing_ok=True)


__all__ = ["FlushReport", "PackLabServerClient", "ServerError", "SyncAgent"]
