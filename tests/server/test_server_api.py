from __future__ import annotations

import json
import socket
import threading
import urllib.error
import urllib.request
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from packlab_server.api import PackLabServer
from packlab_server.auth import TokenRegistry
from packlab_server.store import LibraryStore, StoreError

TOKENS = {"design-token": ("dee", "design"), "wh-token": ("wally", "warehouse")}


class Client:
    def __init__(self, base: str, token: str | None) -> None:
        self.base, self.token, self.n = base, token, 0

    def call(
        self,
        method: str,
        path: str,
        body: object = None,
        key: str | None = "auto",
        raw: bytes | None = None,
    ) -> tuple[int, Any]:
        headers = {}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        if key == "auto":
            self.n += 1
            key = f"{self.token}-{self.n}"
        if key:
            headers["Idempotency-Key"] = key
        data = raw if raw is not None else (None if body is None else json.dumps(body).encode())
        request = urllib.request.Request(
            self.base + path, data=data, method=method, headers=headers
        )
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                payload, status = response.read(), response.status
        except urllib.error.HTTPError as exc:
            payload, status = exc.read(), exc.code
        try:
            return status, json.loads(payload)
        except ValueError:
            return status, payload


@pytest.fixture()
def base(tmp_path: Path) -> Iterator[str]:
    registry = TokenRegistry(
        {TokenRegistry.hash_token(t): {"user": u, "role": r} for t, (u, r) in TOKENS.items()}
    )
    store = LibraryStore(tmp_path / "data")
    server = PackLabServer(("127.0.0.1", 0), store, registry)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()
        store.close()


def test_health_is_public_and_everything_else_needs_a_token(base: str) -> None:
    assert Client(base, None).call("GET", "/health", key=None)[1]["status"] == "ok"
    assert Client(base, None).call("GET", "/v1/items", key=None)[0] == 401
    status, body = Client(base, "wrong").call("GET", "/v1/items", key=None)
    assert status == 401 and body["error"]["code"] == "invalid_token"


def test_design_and_warehouse_share_released_revisions_only(base: str) -> None:
    design, wh = Client(base, "design-token"), Client(base, "wh-token")
    status, uploaded = design.call("POST", "/v1/objects", raw=b"dieline-bytes", key=None)
    assert status == 201
    sha = uploaded["sha256"]
    status, item = design.call(
        "POST",
        "/v1/items",
        {
            "kind": "shipping_case",
            "name": "Case 12x",
            "payload": {"inside_mm": [250, 188, 175]},
            "assets": [sha],
        },
    )
    assert status == 201 and item["version"] == 1
    item_id = item["id"]

    # warehouse cannot see the draft or its asset, and cannot create anything
    assert wh.call("GET", f"/v1/items/{item_id}", key=None)[0] == 404
    assert wh.call("GET", f"/v1/objects/{sha}", key=None)[0] == 404
    assert wh.call("POST", "/v1/items", {"kind": "x", "name": "y"})[0] == 403
    assert wh.call("GET", "/v1/items", key=None)[1]["items"] == []

    status, released = design.call(
        "POST",
        f"/v1/items/{item_id}/release",
        {"expected_version": 1, "metric_status": "DESIGN_NOMINAL"},
    )
    assert status == 200
    rev = released["revisions"][0]
    assert rev["state"] == "RELEASED" and len(rev["digest"]) == 64

    status, seen = wh.call("GET", f"/v1/items/{item_id}", key=None)
    assert status == 200 and seen["revisions"][0]["digest"] == rev["digest"]
    assert seen["head_revision"] is None
    status, blob = wh.call("GET", f"/v1/objects/{sha}", key=None)
    assert status == 200 and blob == b"dieline-bytes"

    status, obs = wh.call(
        "POST",
        f"/v1/items/{item_id}/observations",
        {"revision": 1, "kind": "fit", "text": "12 bottles fit, 2 mm play"},
    )
    assert status == 201 and obs["role"] == "warehouse"
    forbidden = wh.call(
        "POST",
        f"/v1/items/{item_id}/release",
        {"expected_version": 2, "metric_status": "DESIGN_NOMINAL"},
    )
    assert forbidden[0] == 403

    # warehouse feed shows only release/observation events; design sees all
    wh_feed = wh.call("GET", "/v1/feed?after=0", key=None)[1]["events"]
    assert [e["event"] for e in wh_feed] == ["revision.released", "observation.added"]
    design_feed = design.call("GET", "/v1/feed", key=None)[1]["events"]
    assert [e["event"] for e in design_feed] == [
        "item.created",
        "revision.released",
        "observation.added",
    ]


def test_conflicts_idempotency_and_immutable_releases(base: str) -> None:
    design = Client(base, "design-token")
    _, item = design.call(
        "POST", "/v1/items", {"kind": "bottle", "name": "B1", "payload": {"h": 1}}
    )
    item_id = item["id"]
    draft = f"/v1/items/{item_id}/draft"
    stale = design.call("PUT", draft, {"expected_version": 9, "payload": {}})
    assert stale[0] == 409 and stale[1]["error"]["code"] == "version_conflict"

    first = design.call("PUT", draft, {"expected_version": 1, "payload": {"h": 2}}, key="k1")
    again = design.call("PUT", draft, {"expected_version": 1, "payload": {"h": 2}}, key="k1")
    assert first == again and first[1]["version"] == 2
    reused = design.call("PUT", draft, {"expected_version": 1, "payload": {"h": 3}}, key="k1")
    assert reused[0] == 422
    assert design.call("POST", "/v1/items", {"kind": "a", "name": "b"}, key=None)[0] == 400

    design.call(
        "POST",
        f"/v1/items/{item_id}/release",
        {"expected_version": 2, "metric_status": "METRIC_UNVERIFIED"},
    )
    _, edited = design.call("PUT", draft, {"expected_version": 3, "payload": {"h": 5}})
    revs = {r["revision"]: r for r in edited["revisions"]}
    assert revs[1]["state"] == "RELEASED" and revs[1]["payload"] == {"h": 2}
    assert revs[2]["state"] == "DRAFT" and edited["released_revision"] == 1
    bad = design.call(
        "POST",
        f"/v1/items/{item_id}/release",
        {"expected_version": 4, "metric_status": "VERIFIED_BY_ME"},
    )
    assert bad[0] == 400


def _status(call: Any) -> int | None:
    try:
        call()
    except StoreError as exc:
        return exc.status
    return None


def test_checkout_blocks_other_users(tmp_path: Path) -> None:
    store = LibraryStore(tmp_path)
    item = store.create_item("ann", "bottle", "B", {}, [])
    store.checkout("ann", item["id"])
    assert _status(lambda: store.update_draft("bob", item["id"], 1, {}, [])) == 423
    assert _status(lambda: store.checkout("bob", item["id"])) == 423
    store.update_draft("ann", item["id"], 1, {"x": 1}, [])
    store.checkin("ann", item["id"])
    store.checkout("bob", item["id"])
    store.close()


def test_expired_checkout_no_longer_blocks(tmp_path: Path) -> None:
    now = [1000.0]
    store = LibraryStore(tmp_path, clock=lambda: now[0])
    item = store.create_item("ann", "bottle", "B", {}, [])
    store.checkout("ann", item["id"], ttl_s=60)
    now[0] += 61
    store.update_draft("bob", item["id"], 1, {"x": 1}, [])
    store.close()


def test_feed_cursor_pages_without_gaps(tmp_path: Path) -> None:
    store = LibraryStore(tmp_path)
    for n in range(5):
        store.create_item("ann", "bottle", f"B{n}", {}, [])
    seen: list[int] = []
    cursor = 0
    while True:
        page = store.feed(cursor, limit=2)
        seen += [e["seq"] for e in page["events"]]
        cursor = page["cursor"]
        if not page["has_more"]:
            break
    assert seen == [1, 2, 3, 4, 5]
    store.close()


def test_data_survives_a_restart(tmp_path: Path) -> None:
    store = LibraryStore(tmp_path)
    item = store.create_item("ann", "bottle", "B", {"h": 1}, [store.put_object(b"x")])
    store.close()
    again = LibraryStore(tmp_path)
    assert again.get_item(item["id"], include_drafts=True)["revisions"][0]["payload"] == {"h": 1}
    again.close()


def test_unknown_assets_and_bad_hashes_are_refused(tmp_path: Path) -> None:
    store = LibraryStore(tmp_path)
    assert _status(lambda: store.create_item("ann", "bottle", "B", {}, ["0" * 64])) == 404
    assert _status(lambda: store.object_path("../../etc/passwd")) == 400
    store.close()


def _raw_http(base: str, request: bytes) -> bytes:
    host, port = base.removeprefix("http://").split(":")
    with socket.create_connection((host, int(port)), timeout=10) as sock:
        sock.sendall(request)
        chunks = []
        while chunk := sock.recv(65536):
            chunks.append(chunk)
    return b"".join(chunks)


def test_refused_request_body_is_never_parsed_as_a_second_request(base: str) -> None:
    crlf = bytes([13, 10])

    def message(*lines: str) -> bytes:
        return crlf.join(line.encode() for line in lines) + crlf + crlf

    smuggled = message("GET /v1/items HTTP/1.1", "Host: x", "Authorization: Bearer wh-token")
    head = message("POST /v1/items HTTP/1.1", "Host: x", f"Content-Length: {len(smuggled)}")
    answer = _raw_http(base, head + smuggled)
    assert answer.count(b"HTTP/1.1 ") == 1 and b" 401 " in answer.split(crlf)[0]
    bad_length = message(
        "POST /v1/items HTTP/1.1",
        "Host: x",
        "Authorization: Bearer design-token",
        "Content-Length: abc",
        "Idempotency-Key: k",
    )
    assert b" 400 " in _raw_http(base, bad_length).split(crlf)[0]


def test_a_failing_command_leaves_no_trace_and_its_key_can_be_retried(tmp_path: Path) -> None:
    store = LibraryStore(tmp_path)

    def crash() -> tuple[int, Any]:
        store.create_item("ann", "bottle", "B", {}, [])
        raise RuntimeError("power cut after the write")

    with pytest.raises(RuntimeError):
        store.idempotent("ann", "k1", {"x": 1}, crash)
    assert store.list_items(include_drafts=True) == []
    assert store.feed(0)["events"] == []
    status, item = store.idempotent(
        "ann", "k1", {"x": 1}, lambda: (201, store.create_item("ann", "bottle", "B", {}, []))
    )
    replay = store.idempotent("ann", "k1", {"x": 1}, crash)
    assert status == 201 and replay == (201, item)
    assert len(store.list_items(include_drafts=True)) == 1
    store.close()


def test_metric_verified_cannot_be_self_asserted_and_bad_input_is_400(base: str) -> None:
    design = Client(base, "design-token")
    _, item = design.call("POST", "/v1/items", {"kind": "bottle", "name": "B"})
    item_id = item["id"]
    status, body = design.call(
        "POST",
        f"/v1/items/{item_id}/release",
        {"expected_version": 1, "metric_status": "METRIC_VERIFIED"},
    )
    assert status == 409 and body["error"]["code"] == "metric_verified_needs_evidence"
    assert design.call("POST", f"/v1/items/{item_id}/checkout", {"ttl_s": "60"})[0] == 400
    nan = b'{"kind": "bottle", "name": "N", "payload": {"h": NaN}}'
    assert design.call("POST", "/v1/items", raw=nan)[0] == 400


def test_draft_key_cannot_be_replayed_against_another_item(base: str) -> None:
    design = Client(base, "design-token")
    a = design.call("POST", "/v1/items", {"kind": "bottle", "name": "A"})[1]["id"]
    b = design.call("POST", "/v1/items", {"kind": "bottle", "name": "B"})[1]["id"]
    body = {"expected_version": 1, "payload": {}, "item": b}
    assert design.call("PUT", f"/v1/items/{a}/draft", body, key="same")[0] == 200
    assert design.call("PUT", f"/v1/items/{b}/draft", body, key="same")[0] == 422


def test_observers_do_not_learn_about_drafts_or_who_edits(base: str) -> None:
    design, wh = Client(base, "design-token"), Client(base, "wh-token")
    item_id = design.call("POST", "/v1/items", {"kind": "bottle", "name": "A"})[1]["id"]
    observe = {"revision": 1, "kind": "note", "text": "x"}
    assert wh.call("POST", f"/v1/items/{item_id}/observations", observe)[0] == 404
    design.call(
        "POST",
        f"/v1/items/{item_id}/release",
        {"expected_version": 1, "metric_status": "DESIGN_NOMINAL"},
    )
    design.call("POST", f"/v1/items/{item_id}/checkout", {"ttl_s": 600})
    seen = wh.call("GET", f"/v1/items/{item_id}", key=None)[1]
    assert seen["version"] is None and seen["checked_out_by"] is None


@pytest.mark.parametrize("path", ["/health", "/v1/items"])
def test_a_get_body_is_never_parsed_as_a_second_request(base: str, path: str) -> None:
    crlf = bytes([13, 10])
    smuggled = crlf.join([b"GET /v1/feed HTTP/1.1", b"Host: x", b"Authorization: Bearer wh-token"])
    smuggled += crlf + crlf
    head = crlf.join(
        [
            f"GET {path} HTTP/1.1".encode(),
            b"Host: x",
            b"Authorization: Bearer design-token",
            f"Content-Length: {len(smuggled)}".encode(),
        ]
    )
    answer = _raw_http(base, head + crlf + crlf + smuggled)
    assert answer.count(b"HTTP/1.1 ") == 1 and b" 400 " in answer.split(crlf)[0]


def test_every_response_closes_the_connection(base: str) -> None:
    crlf = bytes([13, 10])
    one = crlf.join([b"GET /health HTTP/1.1", b"Host: x"]) + crlf + crlf
    answer = _raw_http(base, one + one)
    assert answer.count(b"HTTP/1.1 200") == 1 and b"Connection: close" in answer


def test_other_methods_get_the_json_error_envelope(base: str) -> None:
    status, body = Client(base, "design-token").call("DELETE", "/v1/items", key=None)
    assert status == 405 and body["error"]["code"] == "method_not_allowed"
