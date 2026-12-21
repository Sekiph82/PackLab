"""PackLab ERP client against a local MOCK of ERP M57.S03 and its IdP (not the real ERP).

The mock follows the real routes read from fmcg-erp-system (752ea0f): absolute signed upload
URL, FastAPI ``{"detail": {"code", "message"}}`` errors without a retryable field, 409 for a
digest mismatch and for a second upload of a stored artifact.
"""

from __future__ import annotations

import hashlib
import json
import threading
import urllib.parse
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from tests.core.test_erp_contract import COMPANY, ENGINEER, _content

from packlab_core import erp_client as ec_client
from packlab_core import erp_contract as ec
from packlab_core.erp_client import ClientCredentials, ErpClient, ErpRequestError
from packlab_core.erp_sync import load_projection, records_of, sync


class MockErp(ThreadingHTTPServer):
    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _Handler)
        self.tokens_issued = 0
        self.valid_tokens: set[str] = set()
        self.artifacts: dict[str, dict[str, Any]] = {}
        self.releases: dict[str, dict[str, Any]] = {}
        self.upload_host = "127.0.0.1"
        self.redirect_releases = False
        self.drop_next_put_answer = False
        self.feed_events: list[dict[str, Any]] = []
        self.feed_expired = False
        self.client_versions: list[str | None] = []
        self.put_authorizations: list[str | None] = []
        self.device_ids: list[str | None] = []
        self.put_device_ids: list[str | None] = []
        self.load_requests: list[dict[str, Any]] = []
        self.load_optimizer_missing = False
        self.load_request_invalid = False
        self.step_up_fresh = False  # whether the person's token carries a fresh second factor
        self.load_paths: list[str] = []
        self.device_requests: list[dict[str, Any]] = []
        self.completed: list[str] = []
        self.acks: list[dict[str, Any]] = []
        self.erp_1_8 = False  # an ERP before contract 1.9.0: no complete route, ack without checks
        self.ack_strict = False  # contract 1.9.0: set once a client acks with a cursor or completes
        self.epoch = ""  # cursors are c<epoch>.<sequence>; a restore changes the epoch
        self.refuse_next_ack = False

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}"


class _Handler(BaseHTTPRequestHandler):
    server: MockErp

    def log_message(self, *_args: object) -> None:
        pass

    def _reply(self, status: int, body: object, headers: dict[str, str] | None = None) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _body(self) -> bytes:
        return self.rfile.read(int(self.headers.get("Content-Length") or 0))

    def _authorised(self) -> bool:
        self.server.client_versions.append(self.headers.get("X-Client-Version"))
        self.server.device_ids.append(self.headers.get("X-Device-Id"))
        header = self.headers.get("Authorization", "")
        if not header.startswith("Bearer ") or header[7:] not in self.server.valid_tokens:
            self._reply(401, {"detail": "Not authenticated"})
            return False
        return True

    def do_POST(self) -> None:  # noqa: N802
        path = urllib.parse.urlsplit(self.path).path
        # read the whole body before any answer: an early 401 with unread bytes makes Windows
        # reset the socket while the client is still sending (ConnectionAbortedError)
        body = self._body()
        if path == "/token":
            form = urllib.parse.parse_qs(body.decode())
            if form.get("client_secret") != ["s3cret"] or form.get("audience") != ["povu-erp-api"]:
                self._reply(401, {"error": "invalid_client"})
                return
            self.server.tokens_issued += 1
            token = f"token-{self.server.tokens_issued}"
            self.server.valid_tokens.add(token)
            self._reply(200, {"access_token": token, "expires_in": 300})
            return
        if not self._authorised():
            return
        doc = json.loads(body)
        if path == "/api/v1/ecosystem/artifacts/upload-requests":
            known = self.server.artifacts.get(doc["content_sha256"])
            artifact_id = (
                known["id"]
                if known
                else (f"00000000-0000-4000-8000-{len(self.server.artifacts):012d}")
            )
            if not known:
                self.server.artifacts[doc["content_sha256"]] = {
                    "id": artifact_id,
                    "doc": doc,
                    "stored": None,
                }
            stored = bool(known and known["stored"] is not None)
            url = (
                f"http://{self.server.upload_host}:{self.server.server_address[1]}"
                f"/api/v1/ecosystem/artifacts/upload/{artifact_id}?exp=1&sig=x"
            )
            self._reply(
                201,
                {
                    "artifact_id": artifact_id,
                    "upload_url": url,
                    "expires_at": "2026-12-01T10:00:00Z",
                    "already_stored": stored,
                },
            )
        elif path == "/api/v1/identity/devices":
            self.server.device_requests.append(doc)
            if not self.server.step_up_fresh:
                self._reply(
                    401,
                    {"detail": {"code": "step_up_required", "message": "fresh MFA needed"}},
                    {"WWW-Authenticate": 'Bearer error="insufficient_user_authentication"'},
                )
                return
            self._reply(201, {"id": "7e57de01-0000-4000-8000-000000000001", "app": doc["app"]})
        elif path in ("/api/v1/sync/load-plans/solve", "/api/v1/logistics/load-plans/solve"):
            self.server.load_paths.append(path)
            self.server.load_requests.append(doc)
            if self.server.load_request_invalid:
                self._reply(422, {"detail": {"code": "invalid_load_request", "message": "x"}})
                return
            if self.server.load_optimizer_missing:
                self._reply(
                    503,
                    {
                        "detail": {"code": "load_optimizer_not_configured", "message": "x"}
                    },  # ERP shape
                )
                return
            space = doc["bins"][0]
            placed = [
                {
                    "item_id": item["id"],
                    "x_mm": 0,
                    "y_mm": 0,
                    "z_mm": n * item["height_mm"],
                    "rotation": "XYZ",
                }
                for item in doc["items"]
                for n in range(item["copies"])
            ]
            self._reply(
                200,
                {
                    "solver": "PackingSolver (MOCK)",
                    "feasible": True,
                    "optimal": False,
                    "bins_used": 1,
                    "unplaced": {},
                    "bins": [
                        {"bin_id": space["id"], "copies": 1, "weight_kg": 1.0, "items": placed}
                    ],
                },
            )
        elif path.startswith("/api/v1/sync/snapshots/") and path.endswith("/complete"):
            if self.server.erp_1_8:  # the path only matches the GET page route there
                self._reply(405, {"detail": "Method Not Allowed"})
                return
            snapshot_id = path.split("/")[-2]
            self.server.completed.append(snapshot_id)
            self.server.ack_strict = True
            high = len(self.server.feed_events)
            self._reply(
                200,
                {
                    "snapshot_id": snapshot_id,
                    "as_of_sequence": high,
                    "resume_cursor": f"c{self.server.epoch}.{high}",
                },
            )
        elif path == "/api/v1/sync/feed/ack":
            cursor = doc.get("cursor")
            if self.server.refuse_next_ack:
                self.server.refuse_next_ack = False
                self._reply(410, {"code": "cursor_expired", "detail": "feed restored"})
                return
            if not self.server.erp_1_8:  # ERP INT-N010 rules (ecosystem_feed.ack)
                if self.server.ack_strict and not cursor:
                    self._reply(422, {"code": "validation_failed", "detail": "send the cursor"})
                    return
                if cursor:
                    epoch, _, seq = str(cursor)[1:].partition(".")
                    if epoch != self.server.epoch:
                        self._reply(410, {"code": "cursor_expired", "detail": "feed restored"})
                        return
                    if int(doc["sequence"]) > int(seq):
                        self._reply(422, {"code": "validation_failed", "detail": "past the cursor"})
                        return
                    self.server.ack_strict = True
            self.server.acks.append(doc)
            self._reply(
                200,
                {"acked_sequence": doc["sequence"], "high_watermark": len(self.server.feed_events)},
            )
        elif path == "/api/v1/sync/snapshots":
            entities = sorted({e["entity"] for e in self.server.feed_events})
            high = len(self.server.feed_events)
            epoch = self.server.epoch
            self._reply(
                201,
                {
                    "company_id": COMPANY,
                    "snapshot_id": "snap-1",
                    "as_of_sequence": high,
                    "entities": [{"entity": e, "count": 1, "pages": 1} for e in entities],
                    "resume_cursor": f"c{epoch}.{high}",
                    "expires_at": "2026-12-01T10:00:00Z",
                },
            )
        elif path == "/api/v1/ecosystem/packaging-releases":
            if self.server.redirect_releases:
                self._reply(307, {}, {"Location": "http://example.invalid/elsewhere"})
                return
            if ec.spec_digest(doc) != doc["content_sha256"]:
                self._reply(
                    409,
                    {
                        "detail": {
                            "code": "digest_mismatch",
                            "message": "content_sha256 does not match",
                        }
                    },
                )
                return
            created = doc["release_id"] not in self.server.releases
            self.server.releases[doc["release_id"]] = doc
            self._reply(201 if created else 200, {"spec_id": "spec-1", "status": "DRAFT"})
        else:
            self._reply(404, {"detail": "Not Found"})

    def do_GET(self) -> None:  # noqa: N802
        if not self._authorised():
            return
        parts = urllib.parse.urlsplit(self.path)
        query = urllib.parse.parse_qs(parts.query)
        events = self.server.feed_events
        if parts.path == "/api/v1/sync/feed":
            if self.server.feed_expired:
                self.server.feed_expired = False
                self._reply(
                    410,
                    {
                        "error": "expired",
                        "code": "cursor_expired",
                        "detail": "take a snapshot",
                        "retryable": False,
                        "correlation_id": "c-410",
                    },
                )
                return
            cursor = query.get("cursor", [""])[0]
            if cursor and cursor[1:].partition(".")[0] != self.server.epoch:
                self._reply(410, {"code": "cursor_expired", "detail": "feed restored"})
                return
            after = int(cursor.split(".")[1]) if cursor else 0
            rows = [e for e in events if e["sequence"] > after][: int(query["limit"][0])]
            last = rows[-1]["sequence"] if rows else after
            self._reply(
                200,
                {
                    "company_id": COMPANY,
                    "events": rows,
                    "next_cursor": f"c{self.server.epoch}.{last}",
                    "has_more": last < len(events),
                    "high_watermark": len(events),
                },
            )
        elif parts.path.startswith("/api/v1/sync/snapshots/"):
            _, _, snapshot_id, entity = parts.path.rsplit("/", 3)
            rows = [e for e in events if e["entity"] == entity]
            self._reply(
                200,
                {
                    "snapshot_id": snapshot_id,
                    "as_of_sequence": len(events),
                    "entity": entity,
                    "page": 1,
                    "events": rows,
                },
            )
        else:
            self._reply(404, {"detail": "Not Found"})

    def do_PUT(self) -> None:  # noqa: N802
        # ERP 5c2f23ca: the signed single-use link alone authorizes the upload
        self.server.put_authorizations.append(self.headers.get("Authorization"))
        self.server.put_device_ids.append(self.headers.get("X-Device-Id"))
        artifact_id = urllib.parse.urlsplit(self.path).path.rsplit("/", 1)[-1]
        data = self._body()
        entry = next(a for a in self.server.artifacts.values() if a["id"] == artifact_id)
        if entry["stored"] is not None:
            self._reply(
                409, {"detail": "This artifact is already stored; an upload link is used once."}
            )
            return
        if hashlib.sha256(data).hexdigest() != entry["doc"]["content_sha256"]:
            self._reply(422, {"detail": "The uploaded bytes do not match"})
            return
        entry["stored"] = data
        if self.server.drop_next_put_answer:  # stored, but the answer is lost on the way back
            self.server.drop_next_put_answer = False
            self._reply(502, {"detail": "bad gateway"})
            return
        self._reply(200, {"artifact_id": artifact_id, "status": "READY"})


@pytest.fixture()
def erp() -> Iterator[MockErp]:
    server = MockErp()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()


def _client(server: MockErp, secret: str = "s3cret") -> tuple[ErpClient, ClientCredentials]:
    token = ClientCredentials(
        server.base + "/token", "packlab-server", secret, allow_loopback_http=True
    )
    return ErpClient(server.base, token, allow_loopback_http=True, timeout_s=5), token


def _release(tmp_path: Path, artifacts: list[dict[str, Any]]) -> dict[str, Any]:
    content = _content(tmp_path, artifacts=artifacts)
    return ec.packaging_spec_release(
        content,
        approval={
            "decision": "approved",
            "approver": ENGINEER,
            "decided_at": "2026-12-01T09:00:00Z",
            "content_sha256": ec.spec_digest(content),
            "reason": "MOCK test",
        },
        released_at="2026-12-01T09:00:00Z",
    )


def _file(tmp_path: Path, data: bytes = b"<svg/>") -> Path:
    path = tmp_path / "case.svg"
    path.write_bytes(data)
    return path


def test_upload_then_release_round_trip_on_the_mock(erp: MockErp, tmp_path: Path) -> None:
    client, token = _client(erp)
    artifact = client.upload_artifact(_file(tmp_path), "image/svg+xml", "dieline")
    stored = next(a for a in erp.artifacts.values() if a["id"] == artifact["artifact_id"])
    assert stored["stored"] == b"<svg/>"
    again = client.upload_artifact(_file(tmp_path), "image/svg+xml", "dieline")
    assert again["artifact_id"] == artifact["artifact_id"]  # already_stored: no second PUT
    release = _release(tmp_path, [artifact])
    assert client.import_packaging_release(release) == (
        True,
        {"spec_id": "spec-1", "status": "DRAFT"},
    )
    assert client.import_packaging_release(release)[0] is False  # idempotent on release_id
    assert erp.tokens_issued == 1  # cached
    assert erp.put_authorizations == [None]  # the PUT to ERP's own address: link only
    assert "s3cret" not in repr(token)
    # ERP's sync health screen reads the client version from every call (M57.S03.T009)
    assert erp.client_versions and set(erp.client_versions) == {ec_client.CLIENT_VERSION}
    assert ec_client.CLIENT_VERSION.startswith("packlab/")


def test_a_rotated_token_is_fetched_again_once(erp: MockErp, tmp_path: Path) -> None:
    client, _ = _client(erp)
    release = _release(tmp_path, [])
    client.import_packaging_release(release)
    erp.valid_tokens.clear()  # the IdP rotated/revoked it
    assert client.import_packaging_release(release)[0] is False
    assert erp.tokens_issued == 2


def test_a_lost_put_answer_is_recovered_by_asking_again(erp: MockErp, tmp_path: Path) -> None:
    client, _ = _client(erp)
    erp.drop_next_put_answer = True
    with pytest.raises(ErpRequestError) as lost:
        client.upload_artifact(_file(tmp_path), "image/svg+xml", "dieline")
    assert lost.value.retryable  # 502
    artifact = client.upload_artifact(_file(tmp_path), "image/svg+xml", "dieline")
    assert artifact["artifact_id"]  # already_stored on the second call


def test_redirects_are_refused_and_never_count_as_success(erp: MockErp, tmp_path: Path) -> None:
    client, _ = _client(erp)
    erp.redirect_releases = True
    with pytest.raises(ErpRequestError) as refused:
        client.import_packaging_release(_release(tmp_path, []))
    assert refused.value.status == 307 and refused.value.code == "redirect_refused"


def test_the_token_never_goes_to_an_upload_host_other_than_erp(
    erp: MockErp, tmp_path: Path
) -> None:
    client, _ = _client(erp)
    erp.upload_host = "localhost"  # another origin than the configured ERP base URL
    with pytest.raises(ec.ErpContractError, match="host_not_trusted"):
        client.upload_artifact(_file(tmp_path), "image/svg+xml", "dieline")
    allowed = ErpClient(
        erp.base,
        ClientCredentials(
            erp.base + "/token", "packlab-server", "s3cret", allow_loopback_http=True
        ),
        upload_origins=[f"http://localhost:{erp.server_address[1]}"],
        allow_loopback_http=True,
    )
    assert allowed.upload_artifact(_file(tmp_path, b"<svg>2</svg>"), "image/svg+xml", "dieline")
    assert erp.client_versions[-1] == ec_client.CLIENT_VERSION  # the grant call
    assert erp.put_authorizations and set(erp.put_authorizations) == {None}  # PUT: link only


def test_real_error_shape_is_mapped(erp: MockErp, tmp_path: Path) -> None:
    client, _ = _client(erp)
    tampered = {**_release(tmp_path, []), "content_sha256": "0" * 64}
    with pytest.raises(ErpRequestError) as refused:
        client.import_packaging_release(tampered)
    error = refused.value
    assert error.status == 409 and error.code == "digest_mismatch" and not error.retryable
    assert "does not match" in error.detail

    bad_client, _ = _client(erp, secret="wrong")
    with pytest.raises(ErpRequestError) as denied:
        bad_client.import_packaging_release(tampered)
    assert denied.value.code == "invalid_client" and "wrong" not in str(denied.value)


def test_https_is_required_and_unreachable_is_retryable() -> None:
    with pytest.raises(ec.ErpContractError, match="https"):
        ErpClient("http://erp.example.com", lambda: "t")
    with pytest.raises(ec.ErpContractError, match="https"):
        ClientCredentials("http://idp.example.com/token", "id", "secret")
    client = ErpClient("http://127.0.0.1:9", lambda: "t", allow_loopback_http=True, timeout_s=2)
    with pytest.raises(ErpRequestError) as unreachable:
        client.import_packaging_release({"release_id": "r"})
    assert unreachable.value.retryable is True and unreachable.value.code == "unreachable"


def _event(seq: int, entity: str, record: str, code: str) -> dict[str, Any]:
    return {
        "sequence": seq,
        "event_id": f"00000000-0000-4000-8000-{seq:012d}",
        "company_id": COMPANY,
        "entity": entity,
        "record_id": record,
        "op": "upsert",
        "version": seq,
        "committed_at": "2026-12-01T09:00:00Z",
        "data": {"code": code},
    }


def test_feed_and_snapshot_calls_drive_a_sync_over_http(erp: MockErp, tmp_path: Path) -> None:
    client, _ = _client(erp)
    erp.feed_events = [
        _event(1, "packaging_item", "p1", "BTL-1L"),
        _event(2, "supplier", "s1", "S"),
    ]
    path = tmp_path / "erp.json"
    report = sync(client, load_projection(path, COMPANY), path)
    assert report.snapshots_taken == 1 and report.lag == 0
    # contract 1.9.0 (ERP INT-N010): the saved snapshot is confirmed, the pass is acknowledged with its cursor
    assert erp.completed == ["snap-1"] and report.snapshots_confirmed == 1
    assert erp.acks[-1] == {"sequence": 2, "cursor": "c.2"} and report.acked == 2
    erp.feed_events.append(_event(3, "packaging_item", "p2", "CAP-28"))
    assert sync(client, load_projection(path, COMPANY), path).events_applied == 1
    assert erp.acks[-1] == {"sequence": 3, "cursor": "c.3"}
    erp.feed_expired = True  # ERP answers 410 cursor_expired once
    erp.feed_events.append(_event(4, "material", "m1", "LBL"))
    report = sync(client, load_projection(path, COMPANY), path)
    assert report.snapshots_taken == 1
    codes = [r["code"] for r in records_of(load_projection(path, COMPANY), "packaging_item")]
    assert codes == ["BTL-1L", "CAP-28"]
    # an ERP restore (new feed epoch): the old cursor is refused, PackLab rebuilds and acks the new one
    erp.epoch = "2"
    report = sync(client, load_projection(path, COMPANY), path)
    assert report.snapshots_taken == 1 and report.confirm_errors == ()
    assert erp.acks[-1] == {"sequence": 4, "cursor": "c2.4"}
    # an ERP before 1.9.0: no complete route, the ack is taken without checks; the sync still succeeds
    erp.erp_1_8 = True
    erp.feed_expired = True
    erp.feed_events.append(_event(5, "material", "m2", "LBL-2"))
    report = sync(client, load_projection(path, COMPANY), path)
    assert report.snapshots_taken == 1 and report.lag == 0 and report.acked == 5
    assert report.snapshots_confirmed == 0 and len(report.confirm_errors) == 1
    assert report.confirm_errors[0].startswith("complete_snapshot:")


def test_a_refused_ack_is_recorded_and_never_raised(erp: MockErp, tmp_path: Path) -> None:
    client, _ = _client(erp)
    erp.feed_events = [_event(1, "packaging_item", "p1", "BTL-1L")]
    path = tmp_path / "erp.json"
    assert sync(client, load_projection(path, COMPANY), path).acked == 1
    erp.refuse_next_ack = True  # e.g. ERP restored between the page read and the ack
    report = sync(client, load_projection(path, COMPANY), path)
    assert report.acked is None and report.confirm_errors == ("ack_feed: cursor_expired",)
    assert load_projection(path, COMPANY).last_sequence == 1  # the saved data is untouched


def test_load_plan_goes_to_the_erp_optimizer_and_comes_back_checked(erp: MockErp) -> None:
    from packlab_core.load_plan import LoadItem, LoadSpace, load_plan_request

    client, _token = _client(erp)
    request = load_plan_request(
        [LoadSpace("EUR-1", 1200, 800, 1500, 1000)],
        [LoadItem("case-a", 400, 300, 250, 8.5, copies=3)],
    )
    plan = client.solve_load_plan(request)
    assert erp.load_requests == [request]  # sent as built, nothing added
    assert plan.feasible and plan.placed_copies() == {"case-a": 3}
    assert "ERP keeps" in plan.notice
    erp.load_optimizer_missing = True
    with pytest.raises(ErpRequestError) as error:
        client.solve_load_plan(request)
    assert error.value.status == 503 and error.value.code == "load_optimizer_not_configured"
    erp.load_request_invalid = True
    with pytest.raises(ErpRequestError) as error:
        client.solve_load_plan(request)
    assert error.value.status == 422 and error.value.code == "invalid_load_request"


def test_a_person_desktop_sends_its_registered_device_id(erp: MockErp, tmp_path: Path) -> None:
    """Contract 7a: X-Device-Id on every call of a person's desktop; none for a service account."""
    device = "0B5C2F4E-7A1D-4E6B-9C3A-2F8E1D4C6A99"
    token = ClientCredentials(
        erp.base + "/token", "packlab-server", "s3cret", allow_loopback_http=True
    )
    person = ErpClient(erp.base, token, allow_loopback_http=True, device_id=device)
    person.feed_page(None)
    assert erp.device_ids[-1] == device.lower()
    service, _ = _client(erp)
    service.feed_page(None)
    assert erp.device_ids[-1] is None
    with pytest.raises(ec.ErpContractError, match="device_id_must_be_a_uuid"):
        ErpClient(erp.base, token, allow_loopback_http=True, device_id="not-a-uuid")


def test_the_device_id_never_goes_to_a_foreign_upload_host(erp: MockErp, tmp_path: Path) -> None:
    """Review LOW-1."""
    erp.upload_host = "localhost"
    token = ClientCredentials(
        erp.base + "/token", "packlab-server", "s3cret", allow_loopback_http=True
    )
    person = ErpClient(
        erp.base,
        token,
        upload_origins=[f"http://localhost:{erp.server_address[1]}"],
        allow_loopback_http=True,
        device_id="0b5c2f4e-7a1d-4e6b-9c3a-2f8e1d4c6a99",
    )
    assert person.upload_artifact(_file(tmp_path, b"<svg>d</svg>"), "image/svg+xml", "dieline")
    assert erp.device_ids[-1] == "0b5c2f4e-7a1d-4e6b-9c3a-2f8e1d4c6a99"  # the grant, on ERP
    assert erp.put_device_ids == [None]  # the PUT to the foreign signed URL
    with pytest.raises(ec.ErpContractError, match="device_id_must_be_a_uuid"):
        ErpClient(erp.base, token, allow_loopback_http=True, device_id=123)  # type: ignore[arg-type]


def test_a_desktop_registers_its_first_device_with_step_up_then_plans_as_a_person(
    erp: MockErp,
) -> None:
    """Contract 7a (ERP f7f40214): register without X-Device-Id, step-up first; then the
    person's load plan goes to the staff route with the device id."""
    from packlab_core.load_plan import LoadItem, LoadSpace, load_plan_request

    token = ClientCredentials(
        erp.base + "/token", "packlab-server", "s3cret", allow_loopback_http=True
    )
    fresh = ErpClient(erp.base, token, allow_loopback_http=True)
    with pytest.raises(ErpRequestError) as refused:
        fresh.register_device("WAREHOUSE-PC-1")
    assert refused.value.status == 401 and refused.value.code == "step_up_required"
    erp.step_up_fresh = True
    device = fresh.register_device("WAREHOUSE-PC-1")
    assert erp.device_ids[-1] is None  # the registration call itself carries no device
    person = ErpClient(erp.base, token, allow_loopback_http=True, device_id=device)
    with pytest.raises(ec.ErpContractError, match="already_registered"):
        person.register_device("again")
    request = load_plan_request(
        [LoadSpace("P", 1200, 800, 1500, 1000)], [LoadItem("c", 400, 300, 250, 8)]
    )
    person.solve_load_plan(request)
    assert erp.load_paths[-1] == "/api/v1/logistics/load-plans/solve"
    assert erp.device_ids[-1] == device
    fresh.solve_load_plan(request)  # a service account keeps the sync route
    assert erp.load_paths[-1] == "/api/v1/sync/load-plans/solve"


def test_device_registration_body_and_a_person_token_without_refresh(erp: MockErp) -> None:
    """Review L1/L2: the exact body; a person's token (no forget) makes one call on 401."""
    calls: list[int] = []
    token = ClientCredentials(
        erp.base + "/token", "packlab-server", "s3cret", allow_loopback_http=True
    )

    def person_token() -> str:  # a TokenSource-like callable: no forget()
        calls.append(1)
        return token()

    person = ErpClient(erp.base, person_token, allow_loopback_http=True)
    with pytest.raises(ErpRequestError, match="step_up_required"):
        person.register_device("  PC  ")
    assert len(calls) == 1  # no refresh retry without forget()
    erp.step_up_fresh = True
    person.register_device("  " + "W" * 200 + "  ")
    assert erp.device_requests[-1] == {"app": "packlab", "name": "W" * 120}
    with pytest.raises(ec.ErpContractError, match="name_required"):
        person.register_device("   ")
