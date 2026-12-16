"""ERP M60 resumable artifact upload, PackLab client side, against a local fake ERP.

The fake follows fmcg-erp-system docs/PACKLAB_ARTIFACT_UPLOAD.md (6296eef0): announce, GET the
signed link for the offset, PUT chunks with Content-Range (202 / 200 READY / 409 + Upload-Offset),
403 for an expired link, POST <path>/complete, 422 on a digest mismatch.
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
import urllib.parse
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from packlab_core import erp_client
from packlab_core.erp_client import ErpClient, ErpRequestError

_RANGE = re.compile(r"^bytes (\d+)-(\d+)/(\d+)$")


class FakeErp(ThreadingHTTPServer):
    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _Handler)
        self.uploads: dict[str, dict[str, Any]] = {}  # sha256 -> state
        self.grants = 0
        self.calls: list[tuple[str, str, str | None, str | None]] = []  # method, path, range, auth
        self.expire_link_after_chunks: int | None = None
        self.lose_final_answer = False
        self.hide_offset_once = False
        self.max_chunk = 1000
        self.expire_every_chunk = False  # every link dies after one chunk (a slow uplink)
        self.stall = False  # 202 without moving the offset
        self.conflict_without_offset = False
        self.ready_early = False
        self.get_status: int | None = None
        self.redirect_get = False
        self.final_status = "READY"
        self.grant_failures = 0  # upload-requests answers 503 this many times first

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}"


class _Handler(BaseHTTPRequestHandler):
    server: FakeErp

    def log_message(self, *_args: object) -> None:
        pass

    def _reply(self, status: int, body: object, offset: int | None = None) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        if offset is not None:
            self.send_header("Upload-Offset", str(offset))
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _state(self) -> tuple[dict[str, Any] | None, bool]:
        """The upload this link names and whether the link is still valid."""
        parts = urllib.parse.urlsplit(self.path)
        upload_id = parts.path.split("/")[6]
        grant = int(urllib.parse.parse_qs(parts.query)["exp"][0])
        state = next((s for s in self.server.uploads.values() if s["id"] == upload_id), None)
        return state, state is not None and grant == state["grant"] and not state["expired"]

    def _log(self) -> None:
        self.server.calls.append(
            (
                self.command,
                urllib.parse.urlsplit(self.path).path,
                self.headers.get("Content-Range"),
                self.headers.get("Authorization"),
            )
        )

    def do_POST(self) -> None:  # noqa: N802
        self._log()
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        path = urllib.parse.urlsplit(self.path).path
        if path == "/api/v1/ecosystem/artifacts/upload-requests":
            if self.server.grant_failures:
                self.server.grant_failures -= 1
                self._reply(503, {"detail": "unavailable"})
                return
            doc = json.loads(body)
            state = self.server.uploads.setdefault(
                doc["content_sha256"],
                {
                    "id": f"00000000-0000-4000-8000-{len(self.server.uploads):012d}",
                    "doc": doc,
                    "received": bytearray(),
                    "stored": False,
                    "grant": 0,
                    "expired": False,
                    "chunks": 0,
                },
            )
            self.server.grants += 1
            state["grant"], state["expired"] = self.server.grants, False
            url = f"/api/v1/ecosystem/artifacts/upload/{state['id']}?exp={state['grant']}&sig=x"
            self._reply(
                201,
                {
                    "artifact_id": state["id"],
                    "upload_url": url,
                    "expires_at": "2026-12-16T10:00:00Z",
                    "already_stored": state["stored"],
                },
            )
            return
        if path.endswith("/complete"):
            found, valid = self._state()
            if found is None or not valid:
                self._reply(403, {"detail": "link expired"})
                return
            if len(found["received"]) < found["doc"]["byte_size"]:
                self._reply(409, {"detail": "bytes missing"}, len(found["received"]))
                return
            self._finish(found)
            return
        self._reply(404, {})

    def do_GET(self) -> None:  # noqa: N802
        self._log()
        if self.server.redirect_get:
            self.send_response(302)
            self.send_header("Location", "http://127.0.0.1:9/elsewhere")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if self.server.get_status is not None:
            self._reply(self.server.get_status, {"detail": "refused"})
            return
        state, valid = self._state()
        if state is None or not valid:
            self._reply(403, {"detail": "link expired"})
            return
        offset = len(state["received"])
        if self.server.hide_offset_once:  # another worker moved it meanwhile: the client is behind
            self.server.hide_offset_once = False
            offset = 0
        body = {
            "status": "PENDING",
            "received_bytes": offset,
            "byte_size": state["doc"]["byte_size"],
        }
        self._reply(200, body, offset)

    def do_PUT(self) -> None:  # noqa: N802
        self._log()
        data = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        state, valid = self._state()
        if state is None or not valid:
            self._reply(403, {"detail": "link expired"})
            return
        if self.headers.get("Content-Range") is None:  # single PUT: the whole file
            state["received"] = bytearray(data)
            self._finish(state)
            return
        match = _RANGE.match(self.headers["Content-Range"])
        assert match
        first, last, total = (int(g) for g in match.groups())
        assert total == state["doc"]["byte_size"] and last - first + 1 == len(data)
        if len(data) > self.server.max_chunk:
            self._reply(413, {"detail": "chunk too large"})
            return
        if self.server.conflict_without_offset:
            self._reply(409, {"detail": "another upload holds the lock"})
            return
        if self.server.stall:
            self._reply(202, {"received_bytes": len(state["received"])}, len(state["received"]))
            return
        if self.server.ready_early:
            self._reply(200, {"artifact_id": state["id"], "status": "READY"})
            return
        if first != len(state["received"]):
            self._reply(409, {"detail": "wrong offset"}, len(state["received"]))
            return
        state["received"] += data
        state["chunks"] += 1
        if (
            self.server.expire_every_chunk
            or self.server.expire_link_after_chunks == state["chunks"]
        ):
            state["expired"] = True  # the next call on this link answers 403
        if len(state["received"]) < total:
            self._reply(202, {"received_bytes": len(state["received"])}, len(state["received"]))
            return
        if self.server.lose_final_answer:
            self.server.lose_final_answer = False
            self._reply(502, {"detail": "bad gateway"})  # bytes kept, verification never answered
            return
        self._finish(state)

    def _finish(self, state: dict[str, Any]) -> None:
        if hashlib.sha256(bytes(state["received"])).hexdigest() != state["doc"]["content_sha256"]:
            state["received"] = bytearray()  # ERP discards the partial data
            self._reply(422, {"detail": {"code": "artifact_digest_mismatch", "message": "differs"}})
            return
        state["stored"] = self.server.final_status == "READY"
        self._reply(200, {"artifact_id": state["id"], "status": self.server.final_status})


@pytest.fixture()
def erp() -> Iterator[FakeErp]:
    server = FakeErp()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()


def _client(server: FakeErp, chunk: int = 1000) -> ErpClient:
    return ErpClient(
        server.base,
        lambda: "service-token",
        allow_loopback_http=True,
        timeout_s=5,
        resumable_from_bytes=2000,
        chunk_bytes=chunk,
    )


def _file(tmp_path: Path, size: int = 3500) -> Path:
    path = tmp_path / "bottle.glb"
    path.write_bytes(bytes((n * 7) % 251 for n in range(size)))
    return path


def _stored(server: FakeErp, path: Path) -> dict[str, Any]:
    return server.uploads[hashlib.sha256(path.read_bytes()).hexdigest()]


def test_a_large_file_goes_up_in_ordered_chunks_without_the_bearer(
    erp: FakeErp, tmp_path: Path
) -> None:
    path = _file(tmp_path)
    artifact = _client(erp).upload_artifact(path, "model/gltf-binary", "model")
    state = _stored(erp, path)
    assert state["stored"] and bytes(state["received"]) == path.read_bytes()
    assert artifact["artifact_id"] == state["id"] and artifact["byte_size"] == 3500
    puts = [c for c in erp.calls if c[0] == "PUT"]
    assert [c[2] for c in puts] == [
        "bytes 0-999/3500",
        "bytes 1000-1999/3500",
        "bytes 2000-2999/3500",
        "bytes 3000-3499/3500",
    ]
    upload_calls = [c for c in erp.calls if "/upload/" in c[1]]
    assert all(c[3] is None for c in upload_calls)  # the signed link only, never the token
    assert [c[3] for c in erp.calls if c[1].endswith("upload-requests")] == ["Bearer service-token"]
    # again: ERP holds the digest, nothing is sent
    calls = len(erp.calls)
    assert _client(erp).upload_artifact(path, "model/gltf-binary", "model") == artifact
    assert [c[1] for c in erp.calls[calls:]] == ["/api/v1/ecosystem/artifacts/upload-requests"]


def test_a_small_file_keeps_the_single_put(erp: FakeErp, tmp_path: Path) -> None:
    path = _file(tmp_path, 1500)  # below resumable_from_bytes
    _client(erp).upload_artifact(path, "model/gltf-binary", "model")
    assert _stored(erp, path)["stored"]
    assert [(c[0], c[2]) for c in erp.calls] == [("POST", None), ("PUT", None)]


def test_an_expired_link_is_replaced_and_the_upload_carries_on(
    erp: FakeErp, tmp_path: Path
) -> None:
    path = _file(tmp_path)
    erp.expire_link_after_chunks = 2
    _client(erp).upload_artifact(path, "model/gltf-binary", "model")
    state = _stored(erp, path)
    assert state["stored"] and erp.grants == 2
    puts = [c[2] for c in erp.calls if c[0] == "PUT"]
    # 403 on the third chunk, then a fresh link: GET says 2000, the upload resumes there
    assert puts == [
        "bytes 0-999/3500",
        "bytes 1000-1999/3500",
        "bytes 2000-2999/3500",
        "bytes 2000-2999/3500",
        "bytes 3000-3499/3500",
    ]


def test_a_wrong_offset_continues_from_the_servers_offset(erp: FakeErp, tmp_path: Path) -> None:
    path = _file(tmp_path)
    data = path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    erp.uploads[digest] = {  # an earlier, interrupted run left the first chunk on ERP
        "id": "00000000-0000-4000-8000-000000000099",
        "doc": {"content_sha256": digest, "byte_size": len(data)},
        "received": bytearray(data[:1000]),
        "stored": False,
        "grant": 0,
        "expired": False,
        "chunks": 1,
    }
    erp.hide_offset_once = True  # the GET answer is behind: the client starts at 0
    _client(erp).upload_artifact(path, "model/gltf-binary", "model")
    assert _stored(erp, path)["stored"] and bytes(_stored(erp, path)["received"]) == data
    puts = [c[2] for c in erp.calls if c[0] == "PUT"]
    assert puts[:2] == ["bytes 0-999/3500", "bytes 1000-1999/3500"]  # 409 -> from 1000


def test_a_lost_final_answer_is_completed_with_the_complete_call(
    erp: FakeErp, tmp_path: Path
) -> None:
    path = _file(tmp_path)
    erp.lose_final_answer = True
    artifact = _client(erp).upload_artifact(path, "model/gltf-binary", "model")
    assert _stored(erp, path)["stored"] and artifact["artifact_id"]
    tail = [(c[0], c[1].rsplit("/", 1)[-1]) for c in erp.calls[-3:]]
    # after the lost answer: a fresh grant, GET (offset = size), then /complete
    assert tail[0] == ("POST", "upload-requests") and tail[2] == ("POST", "complete")


def test_a_file_changed_after_announcing_is_refused_not_retried(
    erp: FakeErp, tmp_path: Path, monkeypatch
) -> None:
    path = _file(tmp_path)
    real = erp_client._file_digest
    monkeypatch.setattr(erp_client, "_file_digest", lambda p: (real(p)[0], "0" * 64))
    with pytest.raises(ErpRequestError) as refused:
        _client(erp).upload_artifact(path, "model/gltf-binary", "model")
    assert refused.value.status == 422 and not refused.value.retryable
    assert erp.grants == 1  # not sent again: ERP discarded the bytes and they cannot match


def test_limits_are_checked_before_anything_is_sent(erp: FakeErp, tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="chunk_size"):
        ErpClient(erp.base, lambda: "t", allow_loopback_http=True, chunk_bytes=65 * 1024**2)
    client = ErpClient(
        erp.base,
        lambda: "t",
        allow_loopback_http=True,
        resumable_from_bytes=10,
        chunk_bytes=1000,
        max_artifact_bytes=3000,
    )
    with pytest.raises(ValueError, match="too_large"):
        client.upload_artifact(_file(tmp_path), "model/gltf-binary", "model")
    assert erp.calls == []
    assert erp_client.MAX_CHUNK_BYTES == 64 * 1024**2
    assert erp_client.ARTIFACT_MAX_BYTES == 1024**3
    assert 8 * 1024**2 <= erp_client.CHUNK_BYTES <= 32 * 1024**2


def _fails(server: FakeErp, tmp_path: Path, size: int = 3500) -> ErpRequestError:
    with pytest.raises(ErpRequestError) as caught:
        _client(server).upload_artifact(_file(tmp_path, size), "model/gltf-binary", "model")
    return caught.value


def test_a_slow_uplink_takes_as_many_links_as_it_needs_while_each_one_moves(
    erp: FakeErp, tmp_path: Path
) -> None:
    path = _file(tmp_path, 9500)  # ten chunks, every link expires after one of them
    erp.expire_every_chunk = True
    _client(erp).upload_artifact(path, "model/gltf-binary", "model")
    assert _stored(erp, path)["stored"]
    assert erp.grants > erp_client.UPLOAD_IDLE_GRANTS  # progress keeps the call going


def test_links_that_move_nothing_end_the_call(erp: FakeErp, tmp_path: Path) -> None:
    erp.get_status = 403  # every fresh link is refused at once
    error = _fails(erp, tmp_path)
    assert error.status == 403 and error.retryable
    assert erp.grants == erp_client.UPLOAD_IDLE_GRANTS


def test_a_server_that_never_moves_the_offset_is_given_up(erp: FakeErp, tmp_path: Path) -> None:
    erp.stall = True
    error = _fails(erp, tmp_path)
    assert error.code == "upload_stalled"
    assert erp.grants == erp_client.UPLOAD_IDLE_GRANTS  # bounded: no endless loop


def test_a_conflict_without_an_offset_asks_for_a_fresh_link(erp: FakeErp, tmp_path: Path) -> None:
    erp.conflict_without_offset = True
    error = _fails(erp, tmp_path)
    assert error.code == "upload_conflict" and erp.grants == erp_client.UPLOAD_IDLE_GRANTS


def test_a_chunk_too_large_is_refused_without_retrying(erp: FakeErp, tmp_path: Path) -> None:
    erp.max_chunk = 500
    error = _fails(erp, tmp_path)
    assert error.status == 413 and not error.retryable and erp.grants == 1


def test_ready_before_the_last_chunk_is_not_believed(erp: FakeErp, tmp_path: Path) -> None:
    erp.ready_early = True
    error = _fails(erp, tmp_path)
    assert error.code == "upload_ready_early" and not error.retryable


def test_a_redirect_on_the_signed_link_is_refused(erp: FakeErp, tmp_path: Path) -> None:
    erp.redirect_get = True
    error = _fails(erp, tmp_path)
    assert error.code == "redirect_refused" and not error.retryable
    assert not any(c[1] == "/elsewhere" for c in erp.calls)


def test_a_file_that_shrinks_while_uploading_stops(
    erp: FakeErp, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = _file(tmp_path)
    real = erp_client._file_digest

    def digest_then_shrink(p: Path) -> tuple[int, str]:
        answer = real(p)
        p.write_bytes(p.read_bytes()[:2500])  # cut after the announcement was computed
        return answer

    monkeypatch.setattr(erp_client, "_file_digest", digest_then_shrink)
    with pytest.raises(ValueError, match="artifact_changed_while_reading"):
        _client(erp).upload_artifact(path, "model/gltf-binary", "model")


def test_the_announced_name_carries_an_extension_erp_accepts(erp: FakeErp, tmp_path: Path) -> None:
    digest_named = tmp_path / ("ab" * 32)  # how the server's object store names a file
    digest_named.write_bytes(b"<svg/>")
    artifact = _client(erp).upload_artifact(
        digest_named, "image/svg+xml", "dieline", file_name="case-dieline"
    )
    assert artifact["file_name"] == "case-dieline.svg"
    announced = next(iter(erp.uploads.values()))["doc"]
    assert announced["file_name"] == "case-dieline.svg"
    assert erp_client.announced_file_name("Bottle.STP", "model/step") == "Bottle.STP"
    assert erp_client.announced_file_name("photo.png", "image/jpeg") == "photo.png.jpg"
    long = erp_client.announced_file_name("x" * 300, "model/stl")
    assert len(long) == 255 and long.endswith(".stl")
    with pytest.raises(ValueError, match="media_type_not_allowed"):
        erp_client.announced_file_name("a.webp", "image/webp")
    with pytest.raises(ValueError, match="limits_invalid"):
        ErpClient(erp.base, lambda: "t", allow_loopback_http=True, max_artifact_bytes=2 * 1024**3)


def test_a_final_answer_that_is_not_ready_is_not_success(erp: FakeErp, tmp_path: Path) -> None:
    erp.final_status = "QUARANTINED"
    error = _fails(erp, tmp_path)
    assert error.code == "upload_not_ready"


def test_a_failed_grant_is_asked_for_again(erp: FakeErp, tmp_path: Path) -> None:
    erp.grant_failures = 2  # ERP briefly unavailable
    path = _file(tmp_path)
    _client(erp).upload_artifact(path, "model/gltf-binary", "model")
    assert _stored(erp, path)["stored"]


def test_a_long_name_with_a_valid_extension_is_shortened() -> None:
    name = erp_client.announced_file_name("y" * 300 + ".step", "model/step")
    assert len(name) == 255 and name.endswith(".step")
