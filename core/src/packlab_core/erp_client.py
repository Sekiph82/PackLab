"""PackLab server -> ERP client for the POVU contract (PL-0510 transport part).

Server-to-server calls only: an IdP client-credentials Bearer token for the registered PackLab
service account (audience ``povu-erp-api``). Desktops never call these routes. Uses the
standard library only; HTTPS is required except for a loopback test server. Tokens and client
secrets are never logged or put in exceptions.

Routes (ERP M57.S03): POST /api/v1/ecosystem/packaging-releases (body = packaging_spec_release),
POST /api/v1/ecosystem/artifacts/upload-requests (artifact_upload_request ->
artifact_upload_grant), then PUT the bytes to the single-use signed upload URL.
"""

from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .erp_contract import ErpContractError, artifact_ref, artifact_upload_request

ERP_AUDIENCE = "povu-erp-api"
RELEASES_PATH = "/api/v1/ecosystem/packaging-releases"
UPLOAD_REQUESTS_PATH = "/api/v1/ecosystem/artifacts/upload-requests"
_LOOPBACK = {"127.0.0.1", "localhost", "::1"}

Opener = Callable[..., Any]


class ErpRequestError(ErpContractError):
    """A refused or failed ERP call. ``retryable`` follows the contract error envelope (or 5xx/429)."""

    def __init__(self, status: int, code: str, detail: str, retryable: bool) -> None:
        super().__init__(f"erp_{status}_{code}: {detail}")
        self.status = status
        self.code = code
        self.detail = detail
        self.retryable = retryable


def _check_url(url: str, *, allow_loopback_http: bool) -> str:
    parts = urllib.parse.urlsplit(url)
    if parts.scheme == "https" and parts.hostname:
        return url
    if parts.scheme == "http" and allow_loopback_http and parts.hostname in _LOOPBACK:
        return url
    raise ErpContractError("erp_url_must_be_https")


@dataclass
class ClientCredentials:
    """Client-credentials token source with in-memory caching until shortly before expiry."""

    token_url: str
    client_id: str
    client_secret: str
    audience: str = ERP_AUDIENCE
    scope: str = "packaging_release.import artifacts.write"
    allow_loopback_http: bool = False
    opener: Opener = urllib.request.urlopen

    def __post_init__(self) -> None:
        _check_url(self.token_url, allow_loopback_http=self.allow_loopback_http)
        if not self.client_id or not self.client_secret:
            raise ErpContractError("erp_client_credentials_required")
        self._lock = threading.Lock()
        self._token: str | None = None
        self._expires = 0.0

    def __repr__(self) -> str:  # never show the secret
        return f"ClientCredentials(token_url={self.token_url!r}, client_id={self.client_id!r})"

    def __call__(self) -> str:
        with self._lock:
            if self._token and time.monotonic() < self._expires:
                return self._token
            body = urllib.parse.urlencode(
                {
                    "grant_type": "client_credentials",
                    "client_id": self.client_id,
                    "client_secret": self.client_secret,
                    "audience": self.audience,
                    "scope": self.scope,
                }
            ).encode()
            request = urllib.request.Request(
                self.token_url,
                data=body,
                method="POST",
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
            status, answer = _exchange(self.opener, request)
            token = answer.get("access_token") if isinstance(answer, dict) else None
            if status != 200 or not isinstance(token, str) or not token:
                raise ErpRequestError(status, "token_refused", "identity provider refused", False)
            lifetime = answer.get("expires_in", 300)
            lifetime = lifetime if isinstance(lifetime, (int, float)) and lifetime > 0 else 300
            self._token = token
            self._expires = time.monotonic() + max(10.0, float(lifetime) - 30.0)
            return token

    def forget(self) -> None:
        with self._lock:
            self._token, self._expires = None, 0.0


class ErpClient:
    def __init__(
        self,
        base_url: str,
        token: Callable[[], str],
        *,
        timeout_s: float = 30.0,
        allow_loopback_http: bool = False,
        opener: Opener = urllib.request.urlopen,
    ) -> None:
        self.base_url = _check_url(base_url.rstrip("/"), allow_loopback_http=allow_loopback_http)
        self._token = token
        self._timeout = timeout_s
        self._loopback = allow_loopback_http
        self._opener = opener

    def import_packaging_release(self, release: Mapping[str, Any]) -> tuple[bool, dict[str, Any]]:
        """Send an approved release. Returns (created, ERP answer); a repeat of the same
        release_id answers 200 instead of 201 (ERP is idempotent on release_id)."""
        status, answer = self._json("POST", self.base_url + RELEASES_PATH, dict(release))
        return status == 201, answer

    def upload_artifact(self, path: Path, media_type: str, kind: str) -> dict[str, Any]:
        """Announce, then upload one file; returns the contract ``artifact`` with ERP's id."""
        artifact = artifact_ref(Path(path), media_type, kind)
        status, grant = self._json(
            "POST", self.base_url + UPLOAD_REQUESTS_PATH, artifact_upload_request(artifact)
        )
        if not isinstance(grant, dict) or not grant.get("artifact_id"):
            raise ErpRequestError(status, "grant_invalid", "upload grant has no artifact id", False)
        artifact["artifact_id"] = str(grant["artifact_id"])
        if grant.get("already_stored") is True:
            return artifact
        url = str(grant.get("upload_url", ""))
        url = urllib.parse.urljoin(self.base_url + "/", url)
        _check_url(url, allow_loopback_http=self._loopback)
        data = Path(path).read_bytes()
        if len(data) != artifact["byte_size"]:
            raise ErpContractError("artifact_changed_since_announced")
        request = urllib.request.Request(
            url,
            data=data,
            method="PUT",
            headers={**self._auth(), "Content-Type": media_type},
        )
        self._send(request)
        return artifact

    def _json(self, method: str, url: str, body: object) -> tuple[int, Any]:
        request = urllib.request.Request(
            url,
            data=json.dumps(body, separators=(",", ":")).encode("utf-8"),
            method=method,
            headers={**self._auth(), "Content-Type": "application/json"},
        )
        return self._send(request)

    def _send(self, request: urllib.request.Request) -> tuple[int, Any]:
        status, answer = _exchange(self._opener, request, self._timeout)
        if status >= 400:
            if status == 401 and hasattr(self._token, "forget"):
                self._token.forget()  # a rotated or revoked token: fetch a new one next time
            raise _error(status, answer)
        return status, answer

    def _auth(self) -> dict[str, str]:
        return {"Authorization": "Bearer " + self._token(), "Accept": "application/json"}


def _exchange(
    opener: Opener, request: urllib.request.Request, timeout: float = 30.0
) -> tuple[int, Any]:
    try:
        with opener(request, timeout=timeout) as response:
            status, raw = int(response.status), response.read()
    except urllib.error.HTTPError as error:
        status, raw = int(error.code), error.read()
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise ErpRequestError(0, "unreachable", type(error).__name__, True) from None
    try:
        return status, (json.loads(raw) if raw else {})
    except ValueError:
        return status, {"detail": raw[:200].decode("utf-8", "replace")}


def _error(status: int, answer: Any) -> ErpRequestError:
    if isinstance(answer, dict) and isinstance(answer.get("code"), str):  # contract envelope
        return ErpRequestError(
            status,
            answer["code"],
            str(answer.get("detail", "")),
            bool(answer.get("retryable", status >= 500 or status == 429)),
        )
    detail = answer.get("detail", "") if isinstance(answer, dict) else ""
    if isinstance(detail, dict):
        code, text = str(detail.get("code", "http_error")), str(detail.get("message", ""))
    else:
        code, text = "http_error", str(detail)
    return ErpRequestError(status, code, text, status >= 500 or status == 429)


__all__ = [
    "ERP_AUDIENCE",
    "RELEASES_PATH",
    "UPLOAD_REQUESTS_PATH",
    "ClientCredentials",
    "ErpClient",
    "ErpRequestError",
]
