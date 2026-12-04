"""HTTP JSON API of the PackLab Server (stdlib ``http.server``; TLS at the company reverse proxy).

Errors use one envelope: ``{"error": {"code": ..., "detail": ...}}``. Every write needs an
``Idempotency-Key`` header; edits and releases carry ``expected_version``.
"""

from __future__ import annotations

import json
import re
import shutil
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlsplit

from .auth import Authenticator, AuthError, Principal
from .store import MAX_CHUNK_BYTES, LibraryStore, StoreError

SERVICE = "packlab-server"
API_VERSION = "1"
MAX_JSON_BYTES = 10 * 1024 * 1024
# One-shot upload, held in memory: large files use the resumable /v1/uploads (PL-0503).
MAX_OBJECT_BYTES = 256 * 1024 * 1024
_PUBLIC_EVENTS = frozenset({"revision.released", "observation.added", "department_record.added"})
_ITEM = re.compile(r"^/v1/items/([0-9a-f-]{36})(/[a-z]+)?$")
_OBJECT = re.compile(r"^/v1/objects/([0-9a-f]{64})$")
_UPLOAD = re.compile(r"^/v1/uploads/([0-9a-f-]{36})$")


class PackLabServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(
        self, address: tuple[str, int], store: LibraryStore, tokens: Authenticator
    ) -> None:
        super().__init__(address, _Handler)
        self.store = store
        self.tokens = tokens


class _Handler(BaseHTTPRequestHandler):
    server: PackLabServer
    protocol_version = "HTTP/1.1"
    timeout = 60  # seconds; a stalled client cannot hold a worker thread forever
    server_version = SERVICE
    sys_version = ""

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        pass  # no request bodies or tokens in logs; access logging is the proxy's job

    def do_GET(self) -> None:
        self._dispatch("GET")

    def do_POST(self) -> None:
        self._dispatch("POST")

    def do_PUT(self) -> None:
        self._dispatch("PUT")

    def _not_allowed(self) -> None:
        self._error(405, "method_not_allowed")

    do_DELETE = do_PATCH = do_OPTIONS = _not_allowed

    # --- routing -------------------------------------------------------------------------
    def _dispatch(self, method: str) -> None:
        try:
            url = urlsplit(self.path)
            if self.headers.get("Transfer-Encoding"):
                raise _BadRequest("transfer_encoding_not_supported")
            if method == "GET" and (self.headers.get("Content-Length") or "0").strip() != "0":
                raise _BadRequest("get_must_not_have_a_body")
            if method == "GET" and url.path == "/health":
                self._send(200, {"status": "ok", "service": SERVICE, "api_version": API_VERSION})
                return
            principal = self.server.tokens.authenticate(self.headers.get("Authorization"))
            self._route(method, url.path, parse_qs(url.query), principal)
        except AuthError as exc:
            self._error(401, str(exc))
        except StoreError as exc:
            self._error(exc.status, exc.code, exc.detail)
        except _BadRequest as exc:
            self._error(400, str(exc))
        except Exception:  # pragma: no cover - last resort, never leak internals
            self._error(500, "internal_error")

    def _route(self, method: str, path: str, query: dict[str, list[str]], who: Principal) -> None:
        store = self.server.store
        drafts = who.can("read_drafts")
        if path == "/v1/items" and method == "GET":
            self._need(who, "read")
            self._send(200, {"items": store.list_items(include_drafts=drafts)})
        elif path == "/v1/items" and method == "POST":
            self._need(who, "edit")
            body = self._json()
            self._command(
                who,
                body,
                lambda: (
                    201,
                    store.create_item(
                        who.user,
                        _str(body, "kind"),
                        _str(body, "name"),
                        _obj(body, "payload"),
                        _shas(body),
                    ),
                ),
                assets=_shas(body),
            )
        elif path == "/v1/feed" and method == "GET":
            self._need(who, "read")
            after = _int_query(query, "after", 0)
            page = store.feed(after, _int_query(query, "limit", 500))
            if not drafts:
                page["events"] = [e for e in page["events"] if e["event"] in _PUBLIC_EVENTS]
            self._send(200, page)
        elif path == "/v1/objects" and method == "POST":
            self._need(who, "upload")
            self._send(201, {"sha256": store.put_object(self._raw(MAX_OBJECT_BYTES))})
        elif path == "/v1/uploads" and method == "POST":
            self._need(who, "upload")
            body = self._json()
            sha = _str(body, "sha256")
            self._send(201, store.begin_upload(who.user, sha, _int(body, "size")))
        elif match := _UPLOAD.match(path):
            self._need(who, "upload")
            if method == "GET":
                self._send(200, store.upload_status(who.user, match.group(1)))
            elif method == "PUT":
                offset = _int_query(query, "offset", -1)
                chunk = self._raw(MAX_CHUNK_BYTES)
                self._send(200, store.append_upload(who.user, match.group(1), offset, chunk))
            else:
                self._error(405, "method_not_allowed")
        elif (match := _OBJECT.match(path)) and method == "GET":
            self._need(who, "read")
            self._send_object(match.group(1), drafts)
        elif match := _ITEM.match(path):
            self._item_route(method, match.group(1), match.group(2) or "", who)
        else:
            self._error(404, "not_found")

    def _item_route(self, method: str, item_id: str, action: str, who: Principal) -> None:
        store = self.server.store
        if action == "" and method == "GET":
            self._need(who, "read")
            self._send(200, store.get_item(item_id, include_drafts=who.can("read_drafts")))
            return
        body = self._json()
        if action == "/draft" and method == "PUT":
            self._need(who, "edit")
            self._command(
                who,
                {"item": item_id, "draft": body},
                lambda: (
                    200,
                    store.update_draft(
                        who.user,
                        item_id,
                        _int(body, "expected_version"),
                        _obj(body, "payload"),
                        _shas(body),
                    ),
                ),
                assets=_shas(body),
            )
        elif action == "/release" and method == "POST":
            self._need(who, "release")
            self._command(
                who,
                {"item": item_id, "release": body},
                lambda: (
                    200,
                    store.release(
                        who.user,
                        item_id,
                        _int(body, "expected_version"),
                        _str(body, "metric_status"),
                        _str(body, "approver_name") if "approver_name" in body else "",
                    ),
                ),
            )
        elif action == "/checkout" and method == "POST":
            self._need(who, "edit")
            ttl = body.get("ttl_s", 8 * 3600)
            if type(ttl) not in (int, float) or not 60.0 <= ttl <= 7 * 24 * 3600:
                raise _BadRequest("ttl_s_out_of_range")
            self._send(200, store.checkout(who.user, item_id, ttl))
        elif action == "/checkin" and method == "POST":
            force = bool(body.get("force", False))
            self._need(who, "force_checkin" if force else "edit")
            store.checkin(who.user, item_id, force=force)
            self._send(200, {"item_id": item_id, "checked_out_by": None})
        elif action == "/observations" and method == "POST":
            self._need(who, "observe")
            self._command(
                who,
                {"item": item_id, "observation": body},
                lambda: (
                    201,
                    store.add_observation(
                        who.user,
                        who.role,
                        item_id,
                        _int(body, "revision"),
                        _str(body, "kind"),
                        _str(body, "text"),
                    ),
                ),
            )
        elif action in ("/production", "/qc") and method == "POST":
            department = action[1:]
            self._need(who, f"record_{department}")
            self._command(
                who,
                {"item": item_id, department: body},
                lambda: (
                    201,
                    store.add_department_record(
                        who.user, department, item_id, _int(body, "revision"), _obj(body, "record")
                    ),
                ),
            )
        else:
            self._error(404, "not_found")

    # --- helpers -------------------------------------------------------------------------
    def _command(
        self, who: Principal, request: object, run: Any, assets: list[str] | None = None
    ) -> None:
        key = self.headers.get("Idempotency-Key", "")
        if assets:  # bucket downloads happen outside the library lock
            self.server.store.prefetch(assets)
        status, body = self.server.store.idempotent(who.user, key, request, run)
        self._send(status, body)

    @staticmethod
    def _need(who: Principal, permission: str) -> None:
        if not who.can(permission):
            raise StoreError(403, "forbidden", f"role {who.role} lacks {permission}")

    def _raw(self, limit: int) -> bytes:
        if self.headers.get("Transfer-Encoding"):
            raise _BadRequest("transfer_encoding_not_supported")
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError as exc:
            raise _BadRequest("content_length_invalid") from exc
        if length < 0:
            raise _BadRequest("content_length_invalid")
        if length > limit:
            raise StoreError(413, "body_too_large")
        data = self.rfile.read(length)
        if len(data) != length:
            raise _BadRequest("body_truncated")
        return data

    def _json(self) -> dict[str, Any]:
        raw = self._raw(MAX_JSON_BYTES)
        if not raw:
            return {}
        try:
            value = json.loads(raw, parse_constant=_no_constant)
        except ValueError as exc:
            raise _BadRequest("invalid_json") from exc
        if not isinstance(value, dict):
            raise _BadRequest("json_object_required")
        return value

    def _send_object(self, sha: str, drafts: bool) -> None:
        store = self.server.store
        if not store.object_visible(sha, include_drafts=drafts):
            raise StoreError(404, "object_not_found")
        path = store.object_path(sha)
        self.close_connection = True
        self.send_response(200)
        self.send_header("Connection", "close")
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(path.stat().st_size))
        self.send_header("ETag", f'"{sha}"')
        self.end_headers()
        with path.open("rb") as handle:
            shutil.copyfileobj(handle, self.wfile)

    def _send(self, status: int, body: object) -> None:
        data = json.dumps(body).encode("utf-8")
        # One request per connection: a body the handler did not read can never be parsed as
        # the next request (ponytail: no keep-alive; the reverse proxy pools its own side).
        self.close_connection = True
        self.send_response(status)
        self.send_header("Connection", "close")
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _error(self, status: int, code: str, detail: str = "") -> None:
        self._send(status, {"error": {"code": code, "detail": detail}})


class _BadRequest(Exception):
    pass


def _no_constant(name: str) -> Any:
    raise ValueError(f"{name} is not allowed")


def _str(body: dict[str, Any], key: str) -> str:
    value = body.get(key)
    if not isinstance(value, str):
        raise _BadRequest(f"{key}_must_be_a_string")
    return value


def _int(body: dict[str, Any], key: str) -> int:
    value = body.get(key)
    if type(value) is not int:
        raise _BadRequest(f"{key}_must_be_an_integer")
    return value


def _obj(body: dict[str, Any], key: str) -> dict[str, Any]:
    value = body.get(key, {})
    if not isinstance(value, dict):
        raise _BadRequest(f"{key}_must_be_an_object")
    return value


def _shas(body: dict[str, Any]) -> list[str]:
    value = body.get("assets", [])
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise _BadRequest("assets_must_be_a_list_of_sha256")
    return value


def _int_query(query: dict[str, list[str]], key: str, default: int) -> int:
    try:
        return int(query.get(key, [str(default)])[0])
    except ValueError as exc:
        raise _BadRequest(f"{key}_must_be_an_integer") from exc


__all__ = ["API_VERSION", "SERVICE", "PackLabServer"]
