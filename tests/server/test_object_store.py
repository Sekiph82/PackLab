"""PL-0503: the private S3-compatible bucket mirroring the server's objects (mock bucket only)."""

from __future__ import annotations

import hashlib
import os
import re
import threading
import urllib.parse
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from packlab_server.object_store import (
    EMPTY_SHA256,
    ObjectStoreError,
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


def _canonical_query(raw: str) -> str:
    """What S3 signs: each name and value decoded, re-encoded strictly, sorted."""
    pairs = [part.partition("=")[::2] for part in raw.split("&") if part]
    encoded = [
        (
            urllib.parse.quote(urllib.parse.unquote(n), safe="-_.~"),
            urllib.parse.quote(urllib.parse.unquote(v), safe="-_.~"),
        )
        for n, v in pairs
    ]
    return "&".join(f"{n}={v}" for n, v in sorted(encoded))


class MockBucket(ThreadingHTTPServer):
    """Path-style S3: checks every signature and that a PUT body hashes to its declared SHA-256;
    multipart uploads (start, parts, complete, abort) as AWS S3 answers them."""

    daemon_threads = True

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _BucketHandler)
        self.objects: dict[str, bytes] = {}
        self.requests: list[str] = []
        self.tamper = False  # answer GETs with other bytes
        self.no_list_right = False  # HEAD of a missing key answers 403, as AWS without ListBucket
        self.broken = False  # answer with bytes that are not HTTP
        self.uploads: dict[str, dict[int, bytes]] = {}
        self.fail_part = 0  # answer 500 to this part number
        self.complete_error = False  # answer the completion 200 with an <Error> body, as S3 may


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
            path=self.path.partition("?")[0],
            query=_canonical_query(self.path.partition("?")[2]),
            headers=extra,
            payload_sha256=payload,
            amz_date=self.headers["x-amz-date"],
            region="eu-west-1",
            access_key=KEY,
            secret_key=SECRET,
        )
        return self.headers["Authorization"] == expected

    def _answer(self, status: int, body: bytes = b"", etag: str = "") -> None:
        self.send_response(status)
        if etag:
            self.send_header("ETag", etag)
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
        key, _, query = self.path.partition("?")
        if query:
            return self._multipart(key, query, body, payload)
        if self.command == "PUT":
            if hashlib.sha256(body).hexdigest() != payload:
                return self._answer(400)  # XAmzContentSHA256Mismatch
            self.server.objects[key] = body
            return self._answer(200)
        if key not in self.server.objects:
            return self._answer(403 if self.server.no_list_right else 404)
        data = self.server.objects[key]
        return self._answer(200, b"x" + data[1:] if self.server.tamper else data)

    def _multipart(self, key: str, query: str, body: bytes, payload: str) -> None:
        fields = dict(part.split("=", 1) for part in query.split("&"))
        if self.command == "POST" and query == "uploads=":
            upload_id = f"up+{len(self.server.uploads)}/x="  # needs encoding, as real ids may
            self.server.uploads[upload_id] = {}
            return self._answer(
                200,
                b'<InitiateMultipartUploadResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
                + f"<UploadId>{upload_id}</UploadId></InitiateMultipartUploadResult>".encode(),
            )
        upload_id = urllib.parse.unquote(fields["uploadId"])
        if upload_id not in self.server.uploads:
            return self._answer(404)
        parts = self.server.uploads[upload_id]
        if self.command == "PUT":
            number = int(fields["partNumber"])
            if hashlib.sha256(body).hexdigest() != payload:
                return self._answer(400)
            if number == self.server.fail_part:
                return self._answer(500)
            parts[number] = body
            return self._answer(200, etag=f'"{hashlib.md5(body).hexdigest()}"')
        if self.command == "DELETE":
            del self.server.uploads[upload_id]
            return self._answer(204)
        listed = re.findall(rb"<PartNumber>(\d+)</PartNumber><ETag>([^<]+)</ETag>", body)
        expected = [
            (str(n).encode(), f'"{hashlib.md5(parts[n]).hexdigest()}"'.encode())
            for n in sorted(parts)
        ]
        if [(n, e.replace(b"&quot;", b'"')) for n, e in listed] != expected:
            return self._answer(400)  # InvalidPart
        if self.server.complete_error:
            return self._answer(200, b"<Error><Code>InternalError</Code></Error>")
        self.server.objects[key] = b"".join(parts[n] for n in sorted(parts))
        del self.server.uploads[upload_id]
        return self._answer(200, b"<CompleteMultipartUploadResult/>")

    do_GET = do_HEAD = do_PUT = do_POST = do_DELETE = _handle


@pytest.fixture()
def bucket() -> Iterator[MockBucket]:
    server = MockBucket()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


def _mirror(bucket: MockBucket, **sizes: int) -> S3ObjectStore:
    host, port = bucket.server_address[:2]
    return S3ObjectStore(
        f"http://{host}:{port}",
        "packlab-private",
        "eu-west-1",
        KEY,
        SECRET,
        allow_loopback_http=True,
        **sizes,  # type: ignore[arg-type]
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
    # above one PUT's 5 GiB the mirror goes multipart, so the server's own cap applies
    assert store.begin_upload("design", SHA, 5 * 1024**3 + 1)["upload_id"]
    small = LibraryStore(tmp_path / "small", mirror=_mirror(bucket, part_size=10))
    with pytest.raises(StoreError) as too_big:  # more than 10 000 parts: never mirrorable
        small.begin_upload("design", SHA, 100_001)
    assert too_big.value.status == 413
    small.close()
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


def test_objects_above_one_put_go_up_in_signed_parts_and_come_back(
    bucket: MockBucket, tmp_path: Path
) -> None:
    mirror = _mirror(bucket, single_put_limit=1_000, part_size=2_048)
    source = tmp_path / "big.bin"
    source.write_bytes(DATA)
    mirror.put_file(SHA, source)
    assert bucket.objects[OBJECT_KEY] == DATA
    sent = [r.split("?")[1][:11] for r in bucket.requests if "?" in r]
    assert sent == ["uploads=", "partNumber=", "partNumber=", "partNumber=", "uploadId=up"]
    assert not bucket.uploads
    assert mirror.fetch_to(SHA, tmp_path / "back.bin")
    assert (tmp_path / "back.bin").read_bytes() == DATA
    small = tmp_path / "small.bin"  # at or below the limit: still one PUT
    small.write_bytes(DATA[:1_000])
    mirror.put_file(hashlib.sha256(DATA[:1_000]).hexdigest(), small)
    assert bucket.requests[-1].startswith("PUT ") and "?" not in bucket.requests[-1]


@pytest.mark.parametrize("failure", ["part", "completion"])
def test_a_failed_multipart_upload_is_aborted_and_stores_nothing(
    bucket: MockBucket, tmp_path: Path, failure: str
) -> None:
    mirror = _mirror(bucket, single_put_limit=1_000, part_size=2_048)
    source = tmp_path / "big.bin"
    source.write_bytes(DATA)
    bucket.fail_part = 2 if failure == "part" else 0
    bucket.complete_error = failure == "completion"
    with pytest.raises(ObjectStoreError):
        mirror.put_file(SHA, source)
    assert OBJECT_KEY not in bucket.objects
    assert not bucket.uploads  # the abort removed the stored parts
    assert bucket.requests[-1].startswith("DELETE ")


def test_a_multipart_file_that_is_not_its_digest_is_never_completed(
    bucket: MockBucket, tmp_path: Path
) -> None:
    """Review PL0503_MULTIPART_V01 M1: the bucket checks only the parts."""
    mirror = _mirror(bucket, single_put_limit=1_000, part_size=2_048)
    source = tmp_path / "other.bin"
    source.write_bytes(b"y" + DATA[1:])
    with pytest.raises(ObjectStoreError) as error:
        mirror.put_file(SHA, source)
    assert error.value.status == 400
    assert OBJECT_KEY not in bucket.objects and not bucket.uploads
    assert bucket.requests[-1].startswith("DELETE ")


def test_a_file_above_the_mirror_limit_is_refused_before_any_request(
    bucket: MockBucket, tmp_path: Path
) -> None:
    """Review PL0503_MULTIPART_V01 L2: 10 000 parts of 1 byte hold 10 000 bytes."""
    mirror = _mirror(bucket, single_put_limit=1, part_size=1)
    source = tmp_path / "big.bin"
    source.write_bytes(os.urandom(10_001))
    with pytest.raises(ObjectStoreError) as error:
        mirror.put_file(hashlib.sha256(source.read_bytes()).hexdigest(), source)
    assert error.value.status == 413
    assert [r for r in bucket.requests if not r.startswith("HEAD ")] == []
