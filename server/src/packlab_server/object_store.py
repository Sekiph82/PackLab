"""PL-0503: a private S3-compatible bucket that mirrors the server's content-addressed objects.

The local ``objects/`` folder stays the server's working copy (and what ``backup`` copies); every
object is also written to the bucket before the store answers, and an object missing locally
(a disk lost and restored from an older backup) is fetched back from the bucket by its digest.
Requests are signed with AWS Signature Version 4 using the standard library only, path-style
(``https://host/bucket/key``) so AWS S3, MinIO and Ceph RGW all accept them. The payload hash
sent is the object's own SHA-256, so the bucket itself refuses a body that does not match.
An object above 5 GiB (one PUT's limit) goes up as a multipart upload: each part is signed with
its own SHA-256 (the bucket checks every part), a failed upload is aborted, and the whole object
is checked against its digest when it is fetched back.

Settings come from the environment only (the secret never from a file in Git):
PACKLAB_S3_ENDPOINT (https URL), PACKLAB_S3_BUCKET, PACKLAB_S3_REGION, PACKLAB_S3_ACCESS_KEY_ID,
PACKLAB_S3_SECRET_ACCESS_KEY, optional PACKLAB_S3_PREFIX (default ``objects/``). Only a local
mock bucket is tested; a real bucket stays an external gate.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import http.client
import io
import os
import tempfile
import urllib.parse
import xml.etree.ElementTree as ET
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import BinaryIO, Protocol
from xml.sax.saxutils import escape

EMPTY_SHA256 = hashlib.sha256(b"").hexdigest()
MAX_SINGLE_PUT_BYTES = 5 * 1024**3  # S3 refuses one PUT above 5 GiB: multipart beyond
MAX_OBJECT_BYTES = 5 * 1024**4  # S3's largest object
MAX_PARTS = 10_000
DEFAULT_PART_BYTES = 512 * 1024**2  # 10 000 parts of 512 MiB: about 4.9 TiB per object
_TIMEOUT_S = 60.0


class _Readable(Protocol):
    def read(self, size: int, /) -> bytes: ...


class _Slice:
    """The next ``length`` bytes of an open file, read in blocks."""

    def __init__(self, handle: BinaryIO, length: int) -> None:
        self._handle, self._left = handle, length

    def read(self, size: int, /) -> bytes:
        data = self._handle.read(min(size, self._left))
        self._left -= len(data)
        return data


class ObjectStoreError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


def _hmac(key: bytes, text: str) -> bytes:
    return hmac.new(key, text.encode("utf-8"), hashlib.sha256).digest()


def sigv4_authorization(
    *,
    method: str,
    host: str,
    path: str,
    query: str,
    headers: Mapping[str, str],
    payload_sha256: str,
    amz_date: str,
    region: str,
    access_key: str,
    secret_key: str,
    service: str = "s3",
) -> str:
    """The ``Authorization`` value for one request (AWS SigV4). ``headers`` are the headers to
    sign besides host, x-amz-content-sha256 and x-amz-date, which are always signed."""
    signed = {k.lower(): " ".join(str(v).split()) for k, v in headers.items()}
    signed.update({"host": host, "x-amz-content-sha256": payload_sha256, "x-amz-date": amz_date})
    names = sorted(signed)
    canonical = "\n".join(
        [
            method,
            path,
            query,
            "".join(f"{name}:{signed[name]}\n" for name in names),
            ";".join(names),
            payload_sha256,
        ]
    )
    scope = f"{amz_date[:8]}/{region}/{service}/aws4_request"
    to_sign = "\n".join(
        [
            "AWS4-HMAC-SHA256",
            amz_date,
            scope,
            hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
        ]
    )
    key = _hmac(("AWS4" + secret_key).encode("utf-8"), amz_date[:8])
    for part in (region, service, "aws4_request"):
        key = _hmac(key, part)
    signature = hmac.new(key, to_sign.encode("utf-8"), hashlib.sha256).hexdigest()
    return (
        f"AWS4-HMAC-SHA256 Credential={access_key}/{scope},"
        f"SignedHeaders={';'.join(names)},Signature={signature}"
    )


class S3ObjectStore:
    def __init__(
        self,
        endpoint: str,
        bucket: str,
        region: str,
        access_key: str,
        secret_key: str,
        *,
        prefix: str = "objects/",
        allow_loopback_http: bool = False,
        clock: Callable[[], dt.datetime] = lambda: dt.datetime.now(dt.UTC),
        single_put_limit: int = MAX_SINGLE_PUT_BYTES,
        part_size: int = DEFAULT_PART_BYTES,
    ) -> None:
        url = urllib.parse.urlsplit(endpoint.strip())
        loopback = url.hostname in ("127.0.0.1", "::1", "localhost")
        if url.scheme != "https" and not (
            url.scheme == "http" and allow_loopback_http and loopback
        ):
            raise ValueError("PACKLAB_S3_ENDPOINT must be an https URL")
        if url.path not in ("", "/") or url.query or url.fragment or "@" in url.netloc:
            raise ValueError("PACKLAB_S3_ENDPOINT must be a bare origin")
        if not bucket or "/" in bucket or not region or not access_key or not secret_key:
            raise ValueError("S3 bucket, region and credentials are required")
        self.scheme, self.netloc = url.scheme, url.netloc
        self.bucket, self.region, self.prefix = bucket, region, prefix
        self._access_key, self._secret_key = access_key, secret_key
        self._clock = clock
        # tests lower both; S3 wants parts of 5 MiB to 5 GiB (all but the last), not checked
        self.single_put_limit, self.part_size = single_put_limit, part_size
        self.max_object_bytes = min(MAX_OBJECT_BYTES, part_size * MAX_PARTS)

    def _key_path(self, sha: str) -> str:
        key = f"{self.prefix}{sha[:2]}/{sha[2:4]}/{sha}"
        return "/" + urllib.parse.quote(f"{self.bucket}/{key}", safe="/-_.~")

    def _request(
        self,
        method: str,
        sha: str,
        payload_sha256: str,
        body: _Readable | None = None,
        length: int = 0,
        query: str = "",
    ) -> http.client.HTTPResponse:
        """One signed request; ``query`` must already be canonical (sorted, encoded)."""
        path = self._key_path(sha)
        amz_date = self._clock().strftime("%Y%m%dT%H%M%SZ")
        headers = {"content-length": str(length)} if method in ("PUT", "POST") else {}
        auth = sigv4_authorization(
            method=method,
            host=self.netloc,
            path=path,
            query=query,
            headers=headers,
            payload_sha256=payload_sha256,
            amz_date=amz_date,
            region=self.region,
            access_key=self._access_key,
            secret_key=self._secret_key,
        )
        connection_type = (
            http.client.HTTPSConnection if self.scheme == "https" else http.client.HTTPConnection
        )
        connection = connection_type(self.netloc, timeout=_TIMEOUT_S)
        try:
            target = f"{path}?{query}" if query else path
            connection.putrequest(method, target, skip_host=True, skip_accept_encoding=True)
            connection.putheader("Host", self.netloc)
            connection.putheader("x-amz-content-sha256", payload_sha256)
            connection.putheader("x-amz-date", amz_date)
            connection.putheader("Authorization", auth)
            for name, value in headers.items():
                connection.putheader(name, value)
            connection.endheaders()
            if body is not None:
                for block in iter(lambda: body.read(1024 * 1024), b""):
                    connection.send(block)
            return connection.getresponse()
        except (OSError, http.client.HTTPException) as error:
            connection.close()
            raise ObjectStoreError(0, f"object store unreachable: {type(error).__name__}") from None

    def exists(self, sha: str) -> bool:
        response = self._request("HEAD", sha, EMPTY_SHA256)
        response.read()
        if response.status == 404:
            return False
        if response.status != 200:
            raise ObjectStoreError(response.status, f"object store HEAD failed ({response.status})")
        return True

    def put_file(self, sha: str, path: Path) -> None:
        """Store the file under its digest; the bucket checks the body against ``sha``."""
        try:
            if self.exists(sha):  # content-addressed: the same digest is the same bytes
                return
        except ObjectStoreError as error:
            if error.status != 403:  # 403: no ListBucket right, so HEAD cannot say 404; PUT
                raise
        with Path(path).open("rb") as handle:
            size = os.fstat(handle.fileno()).st_size
            if size > self.max_object_bytes:
                raise ObjectStoreError(413, "object too large for the object store")
            if size > self.single_put_limit:
                return self._put_multipart(sha, handle, size)
            response = self._request("PUT", sha, sha, handle, size)
        response.read()
        if response.status != 200:
            raise ObjectStoreError(response.status, f"object store PUT failed ({response.status})")

    def _put_multipart(self, sha: str, handle: BinaryIO, size: int) -> None:
        response = self._request("POST", sha, EMPTY_SHA256, query="uploads=")
        answer = response.read()
        if response.status != 200:
            raise ObjectStoreError(response.status, f"multipart start failed ({response.status})")
        upload_id = _xml_text(answer, "UploadId")
        upload_query = "uploadId=" + urllib.parse.quote(upload_id, safe="-_.~")
        try:
            etags: list[str] = []
            whole = hashlib.sha256()  # the bucket checks parts only: the address is checked here
            for number, offset in enumerate(range(0, size, self.part_size), start=1):
                length = min(self.part_size, size - offset)
                handle.seek(offset)
                digest, part = hashlib.sha256(), _Slice(handle, length)
                for block in iter(lambda: part.read(1024 * 1024), b""):
                    digest.update(block)
                    whole.update(block)
                handle.seek(offset)
                response = self._request(
                    "PUT",
                    sha,
                    digest.hexdigest(),
                    _Slice(handle, length),
                    length,
                    f"partNumber={number}&{upload_query}",
                )
                response.read()
                etag = response.getheader("ETag")
                if response.status != 200 or not etag:
                    raise ObjectStoreError(
                        response.status, f"multipart part {number} failed ({response.status})"
                    )
                etags.append(etag)
            if whole.hexdigest() != sha:  # never complete other bytes under this address
                raise ObjectStoreError(400, "file content does not match its digest")
            parts = "".join(
                f"<Part><PartNumber>{n}</PartNumber><ETag>{escape(e)}</ETag></Part>"
                for n, e in enumerate(etags, start=1)
            )
            body = f"<CompleteMultipartUpload>{parts}</CompleteMultipartUpload>".encode()
            response = self._request(
                "POST",
                sha,
                hashlib.sha256(body).hexdigest(),
                io.BytesIO(body),
                len(body),
                upload_query,
            )
            answer = response.read()
            if response.status != 200 or b"<Error>" in answer:  # S3 may report errors in a 200
                raise ObjectStoreError(
                    response.status if response.status != 200 else 502,
                    "multipart completion failed",
                )
        except BaseException:
            try:  # leave no stored parts behind (a lifecycle rule should also expire them)
                self._request("DELETE", sha, EMPTY_SHA256, query=upload_query).read()
            except (ObjectStoreError, OSError, http.client.HTTPException):
                pass
            raise

    def fetch_to(self, sha: str, target: Path) -> bool:
        """Download the object into ``target`` (atomically, digest checked); False if absent."""
        response = self._request("GET", sha, EMPTY_SHA256)
        try:
            if response.status == 404:
                return False
            if response.status != 200:
                raise ObjectStoreError(
                    response.status, f"object store GET failed ({response.status})"
                )
            target.parent.mkdir(parents=True, exist_ok=True)
            # a file of its own: two readers fetching the same object never share one
            fd, partial = tempfile.mkstemp(dir=target.parent, suffix=".fetch")
            digest = hashlib.sha256()
            try:
                with os.fdopen(fd, "wb") as handle:
                    for block in iter(lambda: response.read(1024 * 1024), b""):
                        digest.update(block)
                        handle.write(block)
                if digest.hexdigest() != sha:
                    raise ObjectStoreError(502, "object store returned different content")
                if not target.exists():  # another reader may have put it there meanwhile
                    try:
                        os.replace(partial, target)
                    except OSError:
                        if not target.exists():  # Windows: refused while a reader has it open
                            raise
            finally:
                if os.path.exists(partial):
                    os.unlink(partial)
            return True
        except http.client.HTTPException:
            raise ObjectStoreError(0, "object store answer broken off") from None
        finally:
            response.close()


def _xml_text(document: bytes, name: str) -> str:
    """The text of the first element called ``name`` (any namespace) in a bucket answer."""
    try:
        root = ET.fromstring(document)
    except ET.ParseError:
        raise ObjectStoreError(502, "object store answer is not XML") from None
    for element in root.iter():
        if element.tag.rsplit("}", 1)[-1] == name and element.text:
            return element.text
    raise ObjectStoreError(502, f"object store answer has no {name}")


def from_env(env: Mapping[str, str] = os.environ) -> S3ObjectStore | None:
    """The bucket configured by PACKLAB_S3_*, or None when PACKLAB_S3_ENDPOINT is unset."""
    endpoint = env.get("PACKLAB_S3_ENDPOINT", "").strip()
    if not endpoint:
        return None
    required = (
        "PACKLAB_S3_BUCKET",
        "PACKLAB_S3_REGION",
        "PACKLAB_S3_ACCESS_KEY_ID",
        "PACKLAB_S3_SECRET_ACCESS_KEY",
    )
    missing = [name for name in required if not env.get(name, "").strip()]
    if missing:  # names only, never values
        raise ValueError("S3 object store settings missing: " + ", ".join(missing))
    return S3ObjectStore(
        endpoint,
        env["PACKLAB_S3_BUCKET"].strip(),
        env["PACKLAB_S3_REGION"].strip(),
        env["PACKLAB_S3_ACCESS_KEY_ID"].strip(),
        env["PACKLAB_S3_SECRET_ACCESS_KEY"],
        prefix=env.get("PACKLAB_S3_PREFIX", "objects/"),
        allow_loopback_http=env.get("PACKLAB_S3_ALLOW_LOOPBACK_HTTP") == "1",  # local tests only
    )
