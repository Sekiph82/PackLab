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
            return self._answer(404)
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
