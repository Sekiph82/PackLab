"""PL-0503: the private S3-compatible bucket mirroring the server's objects (mock bucket only)."""

from __future__ import annotations

import hashlib
import os
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from packlab_server.object_store import (
    EMPTY_SHA256,
    S3ObjectStore,
    from_env,
    sigv4_authorization,
)
from packlab_server.store import LibraryStore, StoreError

AWS_KEY, AWS_SECRET = "AKIAIOSFODNN7EXAMPLE", "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"
KEY, SECRET = "packlab-test", "not-a-real-secret"


def test_signature_matches_the_published_aws_get_example() -> None:
    """AWS S3 documentation, 'Signature Calculations ... Single Chunk', Example: GET Object."""
    auth = sigv4_authorization(
        method="GET",
        host="examplebucket.s3.amazonaws.com",
        path="/test.txt",
        query="",
        headers={"Range": "bytes=0-9"},
        payload_sha256=EMPTY_SHA256,
        amz_date="20130524T000000Z",
        region="us-east-1",
        access_key=AWS_KEY,
        secret_key=AWS_SECRET,
    )
    assert auth == (
        "AWS4-HMAC-SHA256 Credential=AKIAIOSFODNN7EXAMPLE/20130524/us-east-1/s3/aws4_request,"
        "SignedHeaders=host;range;x-amz-content-sha256;x-amz-date,"
        "Signature=f0e8bdb87c964420e857bd35b5d6ed310bd44f0170aba48dd91039c6036bdb41"
    )


def test_signature_matches_the_published_aws_put_example() -> None:
    """Same documentation page, Example: PUT Object."""
    body = b"Welcome to Amazon S3."
    auth = sigv4_authorization(
        method="PUT",
        host="examplebucket.s3.amazonaws.com",
        path="/test%24file.text",
        query="",
        headers={
            "Date": "Fri, 24 May 2013 00:00:00 GMT",
            "x-amz-storage-class": "REDUCED_REDUNDANCY",
        },
        payload_sha256=hashlib.sha256(body).hexdigest(),
        amz_date="20130524T000000Z",
        region="us-east-1",
        access_key=AWS_KEY,
        secret_key=AWS_SECRET,
    )
    assert auth.endswith(
        "SignedHeaders=date;host;x-amz-content-sha256;x-amz-date;x-amz-storage-class,"
        "Signature=98ad721746da40c64f1a55b78f14c238d841ea1380cd77a1b5971af0ece108bd"
    )


class MockBucket(ThreadingHTTPServer):
    """Path-style S3: checks every signature and that a PUT body hashes to its declared SHA-256."""

    daemon_threads = True

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _BucketHandler)
        self.objects: dict[str, bytes] = {}
        self.requests: list[str] = []
        self.tamper = False  # answer GETs with other bytes
        self.no_list_right = False  # HEAD of a missing key answers 403, as AWS without ListBucket
        self.broken = False  # answer with bytes that are not HTTP


class _BucketHandler(BaseHTTPRequestHandler):
    server: MockBucket

    def log_message(self, *_: object) -> None:
        pass

    def _authorized(self, payload: str) -> bool:
        signed = self.headers["Authorization"].split("SignedHeaders=")[1].split(",")[0].split(";")
        extra = {
            n: self.headers[n]
            for n in signed
            if n not in ("host", "x-amz-content-sha256", "x-amz-date")
        }
        expected = sigv4_authorization(
            method=self.command,
            host=self.headers["Host"],
            path=self.path,
            query="",
            headers=extra,
            payload_sha256=payload,
            amz_date=self.headers["x-amz-date"],
            region="eu-west-1",
            access_key=KEY,
            secret_key=SECRET,
        )
        return self.headers["Authorization"] == expected

    def _answer(self, status: int, body: bytes = b"") -> None:
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _handle(self) -> None:
        self.server.requests.append(f"{self.command} {self.path}")
        if self.server.broken:
            self.wfile.write(b"garbage\r\n\r\n")
            return None
        payload = self.headers["x-amz-content-sha256"]
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if not self._authorized(payload):
            return self._answer(403)
        key = self.path
        if self.command == "PUT":
            if hashlib.sha256(body).hexdigest() != payload:
                return self._answer(400)  # XAmzContentSHA256Mismatch
            self.server.objects[key] = body
            return self._answer(200)
        if key not in self.server.objects:
            return self._answer(403 if self.server.no_list_right else 404)
        data = self.server.objects[key]
        return self._answer(200, b"x" + data[1:] if self.server.tamper else data)

    do_GET = do_HEAD = do_PUT = _handle


@pytest.fixture()
def bucket() -> Iterator[MockBucket]:
    server = MockBucket()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


def _mirror(bucket: MockBucket) -> S3ObjectStore:
    host, port = bucket.server_address[:2]
    return S3ObjectStore(
        f"http://{host}:{port}",
        "packlab-private",
        "eu-west-1",
        KEY,
        SECRET,
        allow_loopback_http=True,
    )


DATA = os.urandom(5_000)
SHA = hashlib.sha256(DATA).hexdigest()
OBJECT_KEY = f"/packlab-private/objects/{SHA[:2]}/{SHA[2:4]}/{SHA}"


def test_stored_objects_reach_the_bucket_and_come_back_when_lost(
    bucket: MockBucket, tmp_path: Path
) -> None:
    store = LibraryStore(tmp_path / "data", mirror=_mirror(bucket))
    assert store.put_object(DATA) == SHA
    assert bucket.objects[OBJECT_KEY] == DATA
    store.put_object(DATA)  # same digest again: checked, never sent twice
    assert bucket.requests.count(f"PUT {OBJECT_KEY}") == 1
    local = store.objects / SHA[:2] / SHA[2:4] / SHA
    local.unlink()  # e.g. the disk was restored from an older backup
    assert store.object_path(SHA).read_bytes() == DATA
    store.close()


def test_a_resumable_upload_is_mirrored_and_an_unreachable_bucket_is_retryable(
    bucket: MockBucket, tmp_path: Path
) -> None:
    store = LibraryStore(tmp_path / "data", mirror=_mirror(bucket))
    session = store.begin_upload("design", SHA, len(DATA))
    bucket.shutdown()
    bucket.server_close()  # the bucket goes away before the last chunk
    with pytest.raises(StoreError) as refused:
        store.append_upload("design", session["upload_id"], 0, DATA)
    assert refused.value.status == 503
    with pytest.raises(StoreError):  # still unreachable: never "already stored" without a copy
        store.begin_upload("design", SHA, len(DATA))
    again = MockBucket()  # back: a new begin copies the local object before answering
    threading.Thread(target=again.serve_forever, daemon=True).start()
    store.mirror = _mirror(again)
    assert store.begin_upload("design", SHA, len(DATA))["already_stored"]
    assert again.objects[OBJECT_KEY] == DATA
    again.shutdown()
    again.server_close()
    store.close()


def test_other_content_from_the_bucket_is_refused(bucket: MockBucket, tmp_path: Path) -> None:
    store = LibraryStore(tmp_path / "data", mirror=_mirror(bucket))
    store.put_object(DATA)
    local = store.objects / SHA[:2] / SHA[2:4] / SHA
    local.unlink()
    bucket.tamper = True
    with pytest.raises(StoreError) as refused:
        store.object_path(SHA)
    assert refused.value.status == 503 and not local.exists()
    assert not list(local.parent.glob("*.fetch"))
    with pytest.raises(StoreError) as missing:
        store.object_path("0" * 64)
    assert missing.value.status == 404
    store.close()


def test_wrong_credentials_are_refused(bucket: MockBucket, tmp_path: Path) -> None:
    host, port = bucket.server_address[:2]
    wrong = S3ObjectStore(
        f"http://{host}:{port}",
        "packlab-private",
        "eu-west-1",
        KEY,
        "other",
        allow_loopback_http=True,
    )
    store = LibraryStore(tmp_path / "data", mirror=wrong)
    with pytest.raises(StoreError) as refused:
        store.put_object(DATA)
    assert refused.value.status == 503 and not bucket.objects
    store.close()


def test_settings_come_from_the_environment() -> None:
    assert from_env({}) is None
    with pytest.raises(ValueError, match="PACKLAB_S3_BUCKET, PACKLAB_S3_SECRET_ACCESS_KEY"):
        from_env(
            {
                "PACKLAB_S3_ENDPOINT": "https://s3.example.com",
                "PACKLAB_S3_REGION": "eu-west-1",
                "PACKLAB_S3_ACCESS_KEY_ID": "k",
            }
        )
    full = {
        "PACKLAB_S3_ENDPOINT": "http://s3.example.com",
        "PACKLAB_S3_BUCKET": "b",
        "PACKLAB_S3_REGION": "r",
        "PACKLAB_S3_ACCESS_KEY_ID": "k",
        "PACKLAB_S3_SECRET_ACCESS_KEY": "s",
    }
    with pytest.raises(ValueError, match="https"):  # plain http only to a local test bucket
        from_env(full)
    with pytest.raises(ValueError, match="bare origin"):
        from_env({**full, "PACKLAB_S3_ENDPOINT": "https://s3.example.com/bucket"})
    store = from_env({**full, "PACKLAB_S3_ENDPOINT": "https://s3.example.com"})
    assert store is not None and store.bucket == "b"


def test_two_readers_fetching_the_same_lost_object_both_get_it_intact(
    bucket: MockBucket, tmp_path: Path
) -> None:
    """Review PL0503_S3_V01 M1: each download writes a temp file of its own."""
    big = os.urandom(3_000_000)
    store = LibraryStore(tmp_path / "data", mirror=_mirror(bucket))
    sha = store.put_object(big)
    local = store.objects / sha[:2] / sha[2:4] / sha
    results: list[object] = []

    def read() -> None:
        try:
            results.append(store.object_path(sha).read_bytes())
        except StoreError as error:
            results.append(error.status)

    for _ in range(3):
        local.unlink(missing_ok=True)
        threads = [threading.Thread(target=read) for _ in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        assert local.read_bytes() == big
    assert len(results) == 12 and all(r == big for r in results), [r for r in results if r != big][
        :1
    ]
    assert not list(local.parent.glob("*.fetch"))
    store.close()


def test_big_uploads_and_missing_list_right_and_broken_answers(
    bucket: MockBucket, tmp_path: Path
) -> None:
    """Review PL0503_S3_V01 M2, L2, L1."""
    store = LibraryStore(tmp_path / "data", mirror=_mirror(bucket))
    with pytest.raises(StoreError) as too_big:  # one PUT cannot carry more than 5 GiB
        store.begin_upload("design", SHA, 5 * 1024**3 + 1)
    assert too_big.value.status == 413
    bucket.no_list_right = True  # HEAD says 403 for a missing key: written anyway
    store.put_object(DATA)
    assert bucket.objects[OBJECT_KEY] == DATA
    bucket.broken = True
    with pytest.raises(StoreError) as broken:
        store.put_object(os.urandom(10))
    assert broken.value.status == 503
    store.close()


def test_an_asset_lost_locally_is_fetched_before_the_library_lock(
    bucket: MockBucket, tmp_path: Path
) -> None:
    """Review PL0503_S3_V01 M3: the check inside a command never downloads."""
    store = LibraryStore(tmp_path / "data", mirror=_mirror(bucket))
    store.put_object(DATA)
    local = store.objects / SHA[:2] / SHA[2:4] / SHA
    local.unlink()
    before = len(bucket.requests)
    with pytest.raises(StoreError) as missing:
        store.create_item("design", "bottle", "B", {}, [SHA])
    assert missing.value.status == 404 and len(bucket.requests) == before
    store.prefetch([SHA, "not-a-digest", 5])  # what the API does before the command
    item = store.create_item("design", "bottle", "B", {}, [SHA])
    assert item["id"] and local.read_bytes() == DATA
    store.close()


def test_the_api_brings_lost_assets_back_for_create_and_draft_update(
    bucket: MockBucket, tmp_path: Path
) -> None:
    """Review PL0503_S3_V01-R1 M1: both commands that name assets prefetch them."""
    from packlab_server.api import PackLabServer
    from packlab_server.auth import TokenRegistry
    from tests.server.test_server_api import TOKENS, Client

    registry = TokenRegistry(
        {TokenRegistry.hash_token(t): {"user": u, "role": r} for t, (u, r) in TOKENS.items()}
    )
    store = LibraryStore(tmp_path / "data", mirror=_mirror(bucket))
    server = PackLabServer(("127.0.0.1", 0), store, registry)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        design = Client(f"http://127.0.0.1:{server.server_address[1]}", "design-token")
        assert design.call("POST", "/v1/objects", raw=DATA)[1]["sha256"] == SHA
        local = store.objects / SHA[:2] / SHA[2:4] / SHA
        local.unlink()  # restored from an older backup
        status, item = design.call(
            "POST", "/v1/items", {"kind": "bottle", "name": "B", "payload": {}, "assets": [SHA]}
        )
        assert status == 201, item
        local.unlink()
        status, draft = design.call(
            "PUT",
            f"/v1/items/{item['id']}/draft",
            {"expected_version": item["version"], "payload": {"h": 1}, "assets": [SHA]},
        )
        assert status == 200, draft
        assert local.read_bytes() == DATA
        local.unlink()
        bucket.broken = True  # bucket down: retryable 503, never a final "not found"
        status, refused = design.call(
            "PUT",
            f"/v1/items/{item['id']}/draft",
            {"expected_version": draft["version"], "payload": {"h": 2}, "assets": [SHA]},
        )
        assert status == 503, refused
    finally:
        server.shutdown()
        server.server_close()
        store.close()
