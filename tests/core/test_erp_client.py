"""PackLab ERP client against a local MOCK of ERP M57.S03 and its IdP (not the real ERP)."""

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

from packlab_core import erp_contract as ec
from packlab_core.erp_client import ClientCredentials, ErpClient, ErpRequestError

TOKEN = "mock-access-token"


class MockErp(ThreadingHTTPServer):
    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _Handler)
        self.token_calls = 0
        self.artifacts: dict[str, dict[str, Any]] = {}
        self.stored: dict[str, bytes] = {}
        self.releases: dict[str, dict[str, Any]] = {}
        self.seen_auth: list[str] = []


class _Handler(BaseHTTPRequestHandler):
    server: MockErp

    def log_message(self, *_args: object) -> None:
        pass

    def _reply(self, status: int, body: object) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _body(self) -> bytes:
        return self.rfile.read(int(self.headers.get("Content-Length") or 0))

    def do_POST(self) -> None:  # noqa: N802
        path = urllib.parse.urlsplit(self.path).path
        if path == "/token":
            form = urllib.parse.parse_qs(self._body().decode())
            self.server.token_calls += 1
            if form.get("client_secret") != ["s3cret"] or form.get("audience") != ["povu-erp-api"]:
                self._reply(401, {"error": "invalid_client"})
                return
            self._reply(200, {"access_token": TOKEN, "expires_in": 300})
            return
        self.server.seen_auth.append(self.headers.get("Authorization", ""))
        if self.headers.get("Authorization") != f"Bearer {TOKEN}":
            self._reply(401, {"detail": "Not authenticated"})
            return
        doc = json.loads(self._body())
        if path == "/api/v1/ecosystem/artifacts/upload-requests":
            known = self.server.artifacts.get(doc["content_sha256"])
            if known and known["stored"]:
                self._reply(
                    201,
                    {
                        "artifact_id": known["id"],
                        "upload_url": "https://x/unused",
                        "expires_at": "2026-12-01T10:00:00Z",
                        "already_stored": True,
                    },
                )
                return
            artifact_id = (
                known["id"]
                if known
                else f"00000000-0000-4000-8000-{len(self.server.artifacts):012d}"
            )
            self.server.artifacts[doc["content_sha256"]] = {
                "id": artifact_id,
                "doc": doc,
                "stored": False,
            }
            self._reply(
                201,
                {
                    "artifact_id": artifact_id,
                    "upload_url": f"/api/v1/ecosystem/artifacts/upload/{artifact_id}?exp=1&sig=x",
                    "expires_at": "2026-12-01T10:00:00Z",
                    "already_stored": False,
                },
            )
        elif path == "/api/v1/ecosystem/packaging-releases":
            if ec.spec_digest(doc) != doc["content_sha256"]:
                self._reply(
                    422,
                    {
                        "error": "validation_failed",
                        "code": "validation_failed",
                        "detail": "digest mismatch",
                        "retryable": False,
                        "correlation_id": "c1",
                    },
                )
                return
            created = doc["release_id"] not in self.server.releases
            self.server.releases[doc["release_id"]] = doc
            self._reply(201 if created else 200, {"spec_id": "spec-1", "status": "DRAFT"})
        else:
            self._reply(404, {"detail": "Not Found"})

    def do_PUT(self) -> None:  # noqa: N802
        if self.headers.get("Authorization") != f"Bearer {TOKEN}":
            self._reply(401, {"detail": "Not authenticated"})
            return
        artifact_id = urllib.parse.urlsplit(self.path).path.rsplit("/", 1)[-1]
        data = self._body()
        entry = next(a for a in self.server.artifacts.values() if a["id"] == artifact_id)
        if hashlib.sha256(data).hexdigest() != entry["doc"]["content_sha256"]:
            self._reply(422, {"detail": "The uploaded bytes do not match"})
            return
        entry["stored"] = True
        self.server.stored[artifact_id] = data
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
    base = f"http://127.0.0.1:{server.server_address[1]}"
    token = ClientCredentials(base + "/token", "packlab-server", secret, allow_loopback_http=True)
    return ErpClient(base, token, allow_loopback_http=True), token


def test_upload_then_release_round_trip_on_the_mock(erp: MockErp, tmp_path: Path) -> None:
    client, token = _client(erp)
    dieline = tmp_path / "case.svg"
    dieline.write_bytes(b"<svg/>")
    artifact = client.upload_artifact(dieline, "image/svg+xml", "dieline")
    assert erp.stored[artifact["artifact_id"]] == b"<svg/>"
    again = client.upload_artifact(dieline, "image/svg+xml", "dieline")  # already stored
    assert again["artifact_id"] == artifact["artifact_id"] and len(erp.stored) == 1
    content = _content(tmp_path, artifacts=[artifact])
    release = ec.packaging_spec_release(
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
    assert client.import_packaging_release(release) == (
        True,
        {"spec_id": "spec-1", "status": "DRAFT"},
    )
    assert client.import_packaging_release(release)[0] is False  # idempotent on release_id
    assert erp.token_calls == 1  # the token is cached
    assert all(header == f"Bearer {TOKEN}" for header in erp.seen_auth)
    assert "s3cret" not in repr(token)
    assert content["company_id"] == COMPANY


def test_refusals_map_to_errors_without_leaking_secrets(erp: MockErp, tmp_path: Path) -> None:
    client, _ = _client(erp)
    tampered = {"release_id": "r", "content_sha256": "0" * 64, **_content(tmp_path)}
    with pytest.raises(ErpRequestError) as refused:
        client.import_packaging_release(tampered)
    assert refused.value.status == 422 and refused.value.code == "validation_failed"
    assert refused.value.retryable is False

    bad_client, _ = _client(erp, secret="wrong")
    with pytest.raises(ErpRequestError) as denied:
        bad_client.import_packaging_release(tampered)
    assert denied.value.code == "token_refused" and "wrong" not in str(denied.value)


def test_https_is_required_and_unreachable_is_retryable() -> None:
    with pytest.raises(ec.ErpContractError, match="https"):
        ErpClient("http://erp.example.com", lambda: "t")
    with pytest.raises(ec.ErpContractError, match="https"):
        ClientCredentials("http://idp.example.com/token", "id", "secret")
    client = ErpClient("http://127.0.0.1:9", lambda: "t", allow_loopback_http=True, timeout_s=2)
    with pytest.raises(ErpRequestError) as unreachable:
        client.import_packaging_release({"release_id": "r"})
    assert unreachable.value.retryable is True and unreachable.value.code == "unreachable"
