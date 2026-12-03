"""Desktop side of the PackLab Server (PL-0505): a client, a local cache and a command queue.

The desktop never writes the server's data directly. Changes wait in a durable queue on
disk (one JSON file per command, numbered in order, each with its own Idempotency-Key, so a
resend after a lost answer is applied once) and go out in order when the server is
reachable. Reading follows the server's ordered change feed from a stored cursor, so a
desktop that was offline catches up on reconnect. One sync run per cache folder at a time
(an operating-system file lock).

The cache is separate from local project storage: it only mirrors what the server holds.
Not yet here: the background process and the Studio wiring (PL-0505 stays open).
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import sys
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

from .erp_client import _NO_REDIRECT_OPENER, _check_url, _origin
from .erp_contract import ErpContractError

CHUNK_BYTES = 8 * 1024 * 1024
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
        try:
            self.base_url = _check_url(
                base_url.rstrip("/"), allow_loopback_http=allow_loopback_http
            )
        except ErpContractError as error:
            raise ServerError(0, "server_url_invalid", str(error)) from None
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
        # a path (queued commands come from files) can never move the token to another host
        if not path.startswith("/") or path.startswith("//") or "@" in path.split("?")[0]:
            raise ServerError(0, "path_invalid", path[:80])
        url = self.base_url + path
        if _origin(url) != _origin(self.base_url):
            raise ServerError(0, "path_invalid", path[:80])
        headers = {"Authorization": "Bearer " + self._token(), "Accept": "application/json"}
        data = raw
        if body is not None:
            data = json.dumps(body, separators=(",", ":")).encode("utf-8")
            headers["Content-Type"] = "application/json"
        elif raw is not None:
            headers["Content-Type"] = "application/octet-stream"
        if key:
            headers["Idempotency-Key"] = key
        request = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            with _NO_REDIRECT_OPENER(request, timeout=self._timeout) as answer:
                status, payload = answer.status, answer.read()
                kind = answer.headers.get_content_type()
        except urllib.error.HTTPError as error:
            status, payload = error.code, error.read()
            kind = error.headers.get_content_type() if error.headers else ""
        except (urllib.error.URLError, OSError, TimeoutError) as error:
            raise ServerError(0, "unreachable", str(error)) from error
        parsed: Any = payload  # an object download stays bytes, even when it looks like JSON
        if kind == "application/json":
            try:
                parsed = json.loads(payload) if payload else None
            except ValueError:
                raise ServerError(status, "invalid_json_answer") from None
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
        # ponytail: whole object in memory; stream to a file when Studio fetches large meshes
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
        offset, stalls = 0, 0
        with source.open("rb") as handle:
            while offset < size:
                handle.seek(offset)
                chunk = handle.read(chunk_size)
                try:
                    answer = self.call("PUT", f"{upload}?offset={offset}", raw=chunk)[1]
                except ServerError as error:
                    if error.code == "upload_not_found":
                        # the last chunk's answer was lost: the server finished and closed the
                        # session; asking again tells whether the object is stored
                        again = self.call("POST", "/v1/uploads", {"sha256": sha, "size": size})
                        if again[1].get("already_stored"):
                            return sha
                        raise
                    if error.code != "upload_offset_mismatch":
                        raise
                    received = int(self.call("GET", upload)[1]["received"])  # resume
                    stalls = stalls + 1 if received <= offset else 0
                    if stalls > 3:
                        raise ServerError(409, "upload_not_advancing") from None
                    offset = received
                    continue
                offset = int(answer["received"])
        return sha


@dataclass(frozen=True, slots=True)
class FlushReport:
    sent: int
    failed: int  # refused by the server: kept in queue/failed for the user to look at
    waiting: int  # still queued (server unreachable or asked to retry)


class SyncAgent:
    """Cache, queue and cursor in one folder, used by one sync run at a time."""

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
        """Queue a server command; it survives restarts and is sent once by ``flush``.

        The command is written and synced to a temp file first, then gets the next free
        number with ``os.link`` (fails when the name exists): a numbered file is always
        complete, so a crash or another process enqueueing at the same time never blocks or
        reorders the queue. Numbers follow queue and failed/ names, so none is reused."""
        key = str(uuid.uuid4())
        command = {"method": method, "path": path, "body": dict(body), "key": key}
        fd, tmp = tempfile.mkstemp(dir=self.queue, prefix=".tmp-")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(command, handle, sort_keys=True)
                handle.flush()
                os.fsync(handle.fileno())
            number = self._next_number()
            while True:
                try:
                    os.link(tmp, self.queue / f"{number:012d}.json")
                    break
                except FileExistsError:
                    number += 1
        finally:
            os.unlink(tmp)
        return key

    def _next_number(self) -> int:
        names = [*self.queue.glob("*.json"), *self.failed.glob("*.json")]
        return max([0, *(int(p.stem) for p in names if p.stem.isdigit())]) + 1

    def pending(self) -> list[dict[str, Any]]:
        return [
            json.loads(p.read_text(encoding="utf-8")) for p in sorted(self.queue.glob("*.json"))
        ]

    def flush(self) -> FlushReport:
        sent = failed = 0
        with _SingleWriter(self.root / "sync.lock"):
            for stale in self.queue.glob(".tmp-*"):  # left by an enqueue that crashed
                with contextlib.suppress(OSError):
                    if time.time() - stale.stat().st_mtime > 3600:
                        stale.unlink()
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
                if after > int(page.get("high_watermark", after)):
                    # the server's feed is behind our cursor (restored data): rebuild the cache
                    for cached in self.items.glob("*.json"):
                        cached.unlink()
                    after = 0
                    continue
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
    return str(uuid.UUID(item_id))  # server item ids are UUIDs: nothing else names a file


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
    """An operating-system lock on one byte, held for the whole run: the OS releases it when
    a process dies, so a crash never blocks the next sync and two runs never overlap."""

    def __init__(self, lock: Path) -> None:
        self.lock = lock
        self._handle: Any = None

    def __enter__(self) -> None:
        handle = open(self.lock, "a+b")  # noqa: SIM115 - held until __exit__
        try:
            handle.seek(0)
            if sys.platform == "win32":
                import msvcrt

                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            handle.close()
            raise ServerError(0, "sync_already_running") from None
        self._handle = handle

    def __exit__(self, *_exc: object) -> None:
        handle, self._handle = self._handle, None
        if handle is None:
            return
        try:
            handle.seek(0)
            if sys.platform == "win32":
                import msvcrt

                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        finally:
            handle.close()


__all__ = ["FlushReport", "PackLabServerClient", "ServerError", "SyncAgent"]
