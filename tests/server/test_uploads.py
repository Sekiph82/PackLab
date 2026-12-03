"""PL-0503: resumable, verified uploads to the PackLab Server."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

import pytest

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
