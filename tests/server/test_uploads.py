"""PL-0503: resumable, verified uploads to the PackLab Server."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

import pytest

from packlab_server import store as store_module
from packlab_server.store import UPLOAD_TTL_S, LibraryStore, StoreError
from tests.server.test_server_api import Client, base  # noqa: F401 - fixture

DATA = os.urandom(70_000)
SHA = hashlib.sha256(DATA).hexdigest()


def test_a_broken_upload_resumes_and_lands_once_verified(base: str) -> None:  # noqa: F811
    design = Client(base, "design-token")
    status, session = design.call(
        "POST", "/v1/uploads", {"sha256": SHA, "size": len(DATA)}, key=None
    )
    assert status == 201 and session["received"] == 0
    path = f"/v1/uploads/{session['upload_id']}"
    assert (
        design.call("PUT", f"{path}?offset=0", raw=DATA[:30_000], key=None)[1]["received"] == 30_000
    )
    # the answer to the next chunk was "lost": the client sends it again
    design.call("PUT", f"{path}?offset=30000", raw=DATA[30_000:60_000], key=None)
    status, body = design.call("PUT", f"{path}?offset=30000", raw=DATA[30_000:60_000], key=None)
    assert status == 409 and body["error"]["detail"] == "60000"
    assert design.call("GET", path, key=None)[1]["received"] == 60_000
    status, done = design.call("PUT", f"{path}?offset=60000", raw=DATA[60_000:], key=None)
    assert status == 200 and done["complete"] and done["sha256"] == SHA
    assert design.call("GET", path, key=None)[0] == 404  # the session is gone
    again = design.call("POST", "/v1/uploads", {"sha256": SHA, "size": len(DATA)}, key=None)[1]
    assert again["already_stored"] and again["upload_id"] is None


def test_wrong_content_never_becomes_an_object_and_others_cannot_touch_a_session(
    base: str,  # noqa: F811
) -> None:
    design, wh = Client(base, "design-token"), Client(base, "wh-token")
    wrong = "0" * 64
    session = design.call("POST", "/v1/uploads", {"sha256": wrong, "size": 10}, key=None)[1]
    path = f"/v1/uploads/{session['upload_id']}"
    assert wh.call("GET", path, key=None)[0] == 403  # warehouse may not upload at all
    status, body = design.call("PUT", f"{path}?offset=0", raw=b"0123456789", key=None)
    assert status == 422 and body["error"]["code"] == "upload_sha256_mismatch"
    assert design.call("GET", f"/v1/objects/{wrong}", key=None)[0] == 404
    session = design.call("POST", "/v1/uploads", {"sha256": SHA, "size": 5}, key=None)[1]
    status, body = design.call(
        "PUT", f"/v1/uploads/{session['upload_id']}?offset=0", raw=b"0123456", key=None
    )
    assert status == 400 and body["error"]["code"] == "upload_exceeds_declared_size"
    for size in (0, -1, 9 * 1024**3):
        assert design.call("POST", "/v1/uploads", {"sha256": SHA, "size": size}, key=None)[0] == 400


def test_sessions_belong_to_their_user_and_expire(tmp_path: Path) -> None:
    now = [1000.0]
    store = LibraryStore(tmp_path, clock=lambda: now[0])
    try:
        upload_id = store.begin_upload("dee", SHA, len(DATA))["upload_id"]
        with pytest.raises(StoreError, match="upload_not_found"):
            store.upload_status("someone-else", upload_id)
        now[0] += UPLOAD_TTL_S + 1
        with pytest.raises(StoreError, match="upload_not_found"):
            store.upload_status("dee", upload_id)
        store.begin_upload("dee", SHA, 1)  # opening a new one sweeps expired folders
        assert len(list(store.uploads.iterdir())) == 1
    finally:
        store.close()


def test_negative_paths_over_http(base: str) -> None:  # noqa: F811
    design, wh = Client(base, "design-token"), Client(base, "wh-token")
    session = design.call("POST", "/v1/uploads", {"sha256": SHA, "size": len(DATA)}, key=None)[1]
    path = f"/v1/uploads/{session['upload_id']}"
    assert wh.call("PUT", f"{path}?offset=0", raw=b"x", key=None)[0] == 403
    assert wh.call("POST", "/v1/uploads", {"sha256": SHA, "size": 1}, key=None)[0] == 403
    assert design.call("PUT", f"{path}?offset=0", raw=b"", key=None)[0] == 400
    assert design.call("PUT", f"{path}?offset=5", raw=b"x", key=None)[0] == 409
    assert design.call("POST", "/v1/uploads", {"sha256": "xyz", "size": 1}, key=None)[0] == 400


def test_caps_activity_expiry_bytes_and_a_busy_target(tmp_path: Path, monkeypatch) -> None:  # noqa: ANN001
    now = [1000.0]
    store = LibraryStore(tmp_path, clock=lambda: now[0])
    try:
        for n in range(store_module.MAX_OPEN_UPLOADS_PER_USER):
            store.begin_upload("dee", f"{n:064x}", 10)
        with pytest.raises(StoreError, match="too_many_open_uploads"):
            store.begin_upload("dee", "f" * 64, 10)
        store.begin_upload("other", "f" * 64, 10)  # the cap is per user
        # a slow upload stays alive while chunks keep coming
        upload_id = store.begin_upload("ann", SHA, len(DATA))["upload_id"]
        for offset in range(0, 60_000, 30_000):
            now[0] += UPLOAD_TTL_S - 10
            store.append_upload("ann", upload_id, offset, DATA[offset : offset + 30_000])
        # the object appears meanwhile and Windows refuses the replace: still a success
        real_replace = store_module.os.replace

        def busy(src: str, dst: object) -> None:
            target = store_module.Path(dst)  # type: ignore[arg-type]
            if target.name != SHA:  # only the object file is busy
                real_replace(src, dst)  # type: ignore[arg-type]
                return
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(DATA)
            raise PermissionError("in use")

        monkeypatch.setattr(store_module.os, "replace", busy)
        done = store.append_upload("ann", upload_id, 60_000, DATA[60_000:])
        monkeypatch.setattr(store_module.os, "replace", real_replace)
        assert done["complete"] and store.object_path(SHA).read_bytes() == DATA
        with pytest.raises(StoreError, match="upload_not_found"):
            store.upload_status("ann", "{" + upload_id + "}")
    finally:
        store.close()


def test_a_sweep_never_removes_an_upload_in_progress(tmp_path: Path) -> None:
    """Review V02 H1: another user opening an upload sweeps, but never a live session."""
    import threading

    store = LibraryStore(tmp_path)
    try:
        data = os.urandom(200 * 512)
        sha = __import__("hashlib").sha256(data).hexdigest()
        upload_id = store.begin_upload("dee", sha, len(data))["upload_id"]
        stop = threading.Event()

        def sweep() -> None:
            while not stop.is_set():
                with store._uploads_lock:
                    store._sweep_uploads()

        sweeper = threading.Thread(target=sweep)
        sweeper.start()
        try:
            for offset in range(0, len(data), 512):
                store.append_upload("dee", upload_id, offset, data[offset : offset + 512])
        finally:
            stop.set()
            sweeper.join()
        assert store.object_path(sha).read_bytes() == data
    finally:
        store.close()


def test_lock_count_and_caps_stay_bounded(tmp_path: Path, monkeypatch) -> None:  # noqa: ANN001
    """Review V02 M4 and L5."""
    import uuid

    store = LibraryStore(tmp_path)
    try:
        for _ in range(2000):
            with pytest.raises(StoreError):
                store.upload_status("dee", str(uuid.uuid4()))
        assert len(store._session_locks) == 64
        half = store_module.MAX_UPLOAD_BYTES
        store.begin_upload("big", "1" * 64, half)
        store.begin_upload("big", "2" * 64, half)  # 16 GiB declared
        with pytest.raises(StoreError, match="too_many_open_uploads"):
            store.begin_upload("big", "3" * 64, 1)
        monkeypatch.setattr(store_module, "MAX_OPEN_UPLOADS", 3)
        store.begin_upload("c", "4" * 64, 1)
        with pytest.raises(StoreError, match="too_many_open_uploads"):
            store.begin_upload("d", "5" * 64, 1)
    finally:
        store.close()


def test_an_oversized_chunk_is_refused(base: str) -> None:  # noqa: F811
    design = Client(base, "design-token")
    session = design.call("POST", "/v1/uploads", {"sha256": SHA, "size": len(DATA)}, key=None)[1]
    import http.client
    import urllib.parse

    url = urllib.parse.urlsplit(base)
    connection = http.client.HTTPConnection(url.hostname, url.port, timeout=10)
    connection.putrequest("PUT", f"/v1/uploads/{session['upload_id']}?offset=0")
    connection.putheader("Authorization", "Bearer design-token")
    connection.putheader("Content-Length", str(store_module.MAX_CHUNK_BYTES + 1))
    connection.endheaders()  # the server refuses on the declared size, before any body
    assert connection.getresponse().status == 413
    connection.close()
