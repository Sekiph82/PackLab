from __future__ import annotations

import json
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
