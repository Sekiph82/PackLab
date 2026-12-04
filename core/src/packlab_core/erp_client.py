"""PackLab server -> ERP client for the POVU contract (PL-0510 transport part).

Server-to-server calls only: an IdP client-credentials Bearer token for the registered PackLab
service account (audience ``povu-erp-api``). Desktops never call these routes. Uses the
standard library only.

Safety rules:
- HTTPS only (a loopback test server is the one exception, and only when asked for).
- Redirects are never followed and only 200/201 count as success, so a token is never carried
  to another host and a redirect is never mistaken for an import.
- The service token is only ever sent to the ERP origin (``base_url``) or an explicitly allowed
  upload origin; a signed upload URL naming any other host is refused.
- Tokens and client secrets never appear in repr, errors or logs.

Routes (ERP M57.S03): POST /api/v1/ecosystem/packaging-releases (body = packaging_spec_release),
POST /api/v1/ecosystem/artifacts/upload-requests (artifact_upload_request ->
artifact_upload_grant), then PUT the bytes to the single-use signed upload URL.
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from typing import Any

from . import __version__
from .erp_contract import (
    ErpContractError,
    artifact_ref,
    artifact_upload_request,
    command_refusal,
)
from .load_plan import LOAD_PLAN_PATH, LoadPlan, parse_load_plan

ERP_AUDIENCE = "povu-erp-api"
CLIENT_VERSION = f"packlab/{__version__}"  # X-Client-Version for ERP sync health
DEVICES_PATH = "/api/v1/identity/devices"
PERSON_LOAD_PLAN_PATH = "/api/v1/logistics/load-plans/solve"  # a person (logistics.view)
# ERP defaults (IDP_MFA_ACR, STEP_UP_MAX_AGE_SECONDS); a deployment may change them
MFA_ACR = "urn:povu:acr:mfa"  # step-up asked for the first device registration
STEP_UP_MAX_AGE_S = 300
RELEASES_PATH = "/api/v1/ecosystem/packaging-releases"
UPLOAD_REQUESTS_PATH = "/api/v1/ecosystem/artifacts/upload-requests"
FEED_PATH = "/api/v1/sync/feed"
COMMANDS_PATH = "/api/v1/sync/commands"  # service scope commands.write
SNAPSHOTS_PATH = "/api/v1/sync/snapshots"
_LOOPBACK = {"127.0.0.1", "localhost", "::1"}
_SUCCESS = (200, 201)

Opener = Callable[..., Any]


class ErpRequestError(ErpContractError):
    """A refused or failed ERP call. ``retryable``: the same call may succeed later."""

    def __init__(
        self, status: int, code: str, detail: str, retryable: bool, correlation_id: str = ""
    ) -> None:
        super().__init__(f"erp_{status}_{code}: {detail}")
        self.status = status
        self.code = code
        self.detail = detail
        self.retryable = retryable
        self.correlation_id = correlation_id


class ErpCommandRejected(ErpRequestError):
    """ERP accepted and stored a command but answered ``status: rejected``. ``code`` is the
    contract code (409-type refusals -> version_conflict, 422-type -> validation_failed,
    forbidden); ``reason`` the PackLab reason (e.g. digest_mismatch, inspection_conflict,
    unknown_dimension) and ``result`` the stored command_result. A replay returns the same.

    ``status`` is a code mapped from the contract code (409/422/403), not the wire status: the
    ERP answered this stored ``rejected`` result with HTTP 200."""

    _STATUS = {"version_conflict": 409, "validation_failed": 422, "forbidden": 403}

    def __init__(self, result: Mapping[str, Any], code: str, reason: str) -> None:
        error = result.get("error") or {}
        super().__init__(
            self._STATUS.get(code, 500 if code == "internal_error" else 400),
            code,
            str(error.get("detail", "")),
            error.get("retryable") is True,
            str(error.get("correlation_id", "")),
        )
        self.reason = reason
        self.result = dict(result)


class TokenRequestError(ErpRequestError):
    """The identity provider refused or failed the client-credentials request: the service
    account setup, not any one ERP call."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_args: Any, **_kwargs: Any) -> None:
        return None  # the 3xx surfaces as an HTTPError and is refused below


_NO_REDIRECT_OPENER = urllib.request.build_opener(_NoRedirect).open


def _origin(url: str) -> tuple[str, str, int | None]:
    parts = urllib.parse.urlsplit(url)
    default = {"https": 443, "http": 80}.get(parts.scheme)
    return parts.scheme, (parts.hostname or "").lower(), parts.port or default


def _check_url(url: str, *, allow_loopback_http: bool) -> str:
    scheme, host, _port = _origin(url)
    if scheme == "https" and host:
        return url
    if scheme == "http" and allow_loopback_http and host in _LOOPBACK:
        return url
    raise ErpContractError("erp_url_must_be_https")


class ClientCredentials:
    """Client-credentials token source, Auth0/Okta style (``client_secret_post`` plus an
    ``audience`` field; ``audience=None`` omits it, e.g. for Keycloak). The ERP only checks the
    token's aud (povu-erp-api), azp/client_id and expiry; which company IdP issues it is a
    deployment choice, so real IdP interoperability stays an external gate. Cached in memory
    until shortly before expiry."""

    def __init__(
        self,
        token_url: str,
        service_account_id: str,
        service_account_secret: str,
        *,
        audience: str | None = ERP_AUDIENCE,
        scope: str = "packaging_release.import artifacts.write",  # add feed.read for sync, commands.write for QC/evidence
        timeout_s: float = 30.0,
        allow_loopback_http: bool = False,
        opener: Opener = _NO_REDIRECT_OPENER,
    ) -> None:
        self.token_url = _check_url(token_url, allow_loopback_http=allow_loopback_http)
        if not service_account_id or not service_account_secret:
            raise ErpContractError("erp_client_credentials_required")
        self.client_id = service_account_id  # the OAuth client id of the ERP service account
        self.__secret = service_account_secret
        self.audience = audience
        self.scope = scope
        self._timeout = timeout_s
        self._opener = opener
        self._lock = threading.Lock()
        self._token: str | None = None
        self._expires = 0.0

    def __repr__(self) -> str:  # never show the secret
        return f"ClientCredentials(token_url={self.token_url!r}, client_id={self.client_id!r})"

    def __call__(self) -> str:
        with self._lock:
            if self._token and time.monotonic() < self._expires:
                return self._token
            form = {
                "grant_type": "client_credentials",
                "client_id": self.client_id,
                "client_secret": self.__secret,
                "scope": self.scope,
            }
            if self.audience:
                form["audience"] = self.audience
            body = urllib.parse.urlencode(form).encode()
            request = urllib.request.Request(
                self.token_url,
                data=body,
                method="POST",
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
            try:
                status, answer = _exchange(self._opener, request, self._timeout)
            except ErpRequestError as error:
                raise TokenRequestError(0, error.code, error.detail, True) from None
            token = answer.get("access_token") if isinstance(answer, dict) else None
            if status not in _SUCCESS or not isinstance(token, str) or not token:
                oauth = answer.get("error") if isinstance(answer, dict) else None
                code = oauth if isinstance(oauth, str) and oauth.isidentifier() else "token_refused"
                raise TokenRequestError(status, code, "identity provider refused", status >= 500)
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
        upload_origins: Iterable[str] = (),
        timeout_s: float = 30.0,
        allow_loopback_http: bool = False,
        opener: Opener = _NO_REDIRECT_OPENER,
        client_version: str = CLIENT_VERSION,
        device_id: str | None = None,
    ) -> None:
        self.base_url = _check_url(base_url.rstrip("/"), allow_loopback_http=allow_loopback_http)
        self.client_version = client_version
        # contract 7a: a person's desktop calls carry the ERP-registered device of this
        # installation; service-account calls carry none
        if device_id is not None and not (isinstance(device_id, str) and _is_uuid(device_id)):
            raise ErpContractError("erp_device_id_must_be_a_uuid")
        self.device_id = None if device_id is None else device_id.lower()
        self._token = token
        self._timeout = timeout_s
        self._loopback = allow_loopback_http
        self._opener = opener
        self._trusted = {_origin(self.base_url)} | {
            _origin(_check_url(o, allow_loopback_http=allow_loopback_http)) for o in upload_origins
        }

    def import_packaging_release(self, release: Mapping[str, Any]) -> tuple[bool, dict[str, Any]]:
        """Send an approved release. Returns (created, ERP answer): 201 created, 200 a repeat
        of the same release_id (ERP is idempotent on it)."""
        status, answer = self._call("POST", self.base_url + RELEASES_PATH, _json(dict(release)))
        return status == 201, answer

    def upload_artifact(self, path: Path, media_type: str, kind: str) -> dict[str, Any]:
        """Announce, then upload one file; returns the contract ``artifact`` with ERP's id.

        Safe to call again after any failure: the ERP answers ``already_stored`` for a digest it
        holds (also when an earlier upload succeeded but its answer was lost)."""
        data = Path(path).read_bytes()
        artifact = artifact_ref(Path(path), media_type, kind)
        if hashlib.sha256(data).hexdigest() != artifact["content_sha256"]:
            raise ErpContractError("artifact_changed_while_reading")
        for attempt in (1, 2):
            grant = self._grant(artifact)
            artifact["artifact_id"] = str(grant["artifact_id"])
            if grant.get("already_stored") is True:
                return artifact
            url = urllib.parse.urljoin(self.base_url + "/", str(grant.get("upload_url", "")))
            _check_url(url, allow_loopback_http=self._loopback)
            if _origin(url) not in self._trusted:
                raise ErpContractError("erp_upload_url_host_not_trusted")
            try:
                # the signed single-use link authorizes the PUT (artifact_upload_grant; ERP
                # 5c2f23ca): the bearer token never goes to the upload URL
                self._call("PUT", url, (data, media_type), bearer=False)
                return artifact
            except ErpRequestError as error:
                # 409: stored meanwhile (a lost answer); ask again and get already_stored
                if error.status != 409 or attempt == 2:
                    raise
        raise AssertionError("unreachable")  # pragma: no cover

    def feed_page(self, cursor: str | None, limit: int = 500) -> dict[str, Any]:
        """One ``change_feed_page`` after ``cursor`` (None/empty: from the start). A pruned
        cursor raises ErpRequestError ``cursor_expired`` (410); a cursor ERP cannot decode,
        e.g. from another company, ``validation_failed`` (422)."""
        query = urllib.parse.urlencode({"cursor": cursor or "", "limit": max(1, min(limit, 500))})
        _status, page = self._call("GET", f"{self.base_url}{FEED_PATH}?{query}", None)
        if not isinstance(page, dict) or not isinstance(page.get("events"), list):
            raise ErpRequestError(200, "feed_page_invalid", "not a change_feed_page", False)
        return page

    def create_snapshot(self) -> dict[str, Any]:
        """A consistent ``snapshot_manifest`` (valid about an hour)."""
        _status, manifest = self._call("POST", self.base_url + SNAPSHOTS_PATH, _json({}))
        if not isinstance(manifest, dict) or not manifest.get("snapshot_id"):
            raise ErpRequestError(201, "snapshot_invalid", "not a snapshot_manifest", False)
        return manifest

    def snapshot_events(self, manifest: Mapping[str, Any]) -> list[dict[str, Any]]:
        """Every record of the snapshot, as ``change_event`` upserts, all entities and pages."""
        snapshot_id = urllib.parse.quote(str(manifest["snapshot_id"]), safe="")
        events: list[dict[str, Any]] = []
        for entry in manifest.get("entities", []):
            entity = urllib.parse.quote(str(entry["entity"]), safe="")
            for page in range(1, int(entry.get("pages", 0)) + 1):
                url = f"{self.base_url}{SNAPSHOTS_PATH}/{snapshot_id}/{entity}?page={page}"
                _status, body = self._call("GET", url, None)
                if not isinstance(body, dict) or not isinstance(body.get("events"), list):
                    raise ErpRequestError(200, "snapshot_page_invalid", "no events", False)
                events.extend(body["events"])
        return events

    def solve_load_plan(self, request: Mapping[str, Any]) -> LoadPlan:
        """Ask ERP's shared load optimizer for a proposal; build ``request`` with
        ``load_plan.load_plan_request``. A service account uses the sync route (scope
        ``load_plan.solve``); a person's desktop (device_id set) the staff route (logistics.view).
        503 ``load_optimizer_not_configured`` and 422 ``invalid_load_request`` arrive as
        ErpRequestError."""
        path = PERSON_LOAD_PLAN_PATH if self.device_id is not None else LOAD_PLAN_PATH
        _status, answer = self._call("POST", self.base_url + path, _json(dict(request)))
        return parse_load_plan(answer, dict(request))

    def register_device(self, name: str) -> str:
        """Register this installation for the signed-in person (contract 7a, ERP f7f40214) and
        return its device id, to be sent as X-Device-Id from then on. Called by a client
        without a device id, right after a sign-in with a fresh second factor (acr
        ``urn:povu:acr:mfa``, max_age 300 s); otherwise ERP answers 401 ``step_up_required``:
        sign in again with step-up and retry."""
        if self.device_id is not None:  # stricter than ERP: one device per installation
            raise ErpContractError("erp_device_already_registered")
        label = name.strip()[:120]
        if not label:
            raise ErpContractError("erp_device_name_required")
        _status, answer = self._call(
            "POST", self.base_url + DEVICES_PATH, _json({"app": "packlab", "name": label})
        )
        device = answer.get("id") if isinstance(answer, dict) else None
        if not isinstance(device, str) or not _is_uuid(device):
            raise ErpRequestError(201, "device_answer_invalid", "no device id", False)
        return device.lower()

    def submit_command(self, command: Mapping[str, Any]) -> dict[str, Any]:
        """POST one contract ``command``; returns its ``command_result`` (applied or
        pending_approval). Retrying with the same command is safe: ERP replays the stored
        result for its idempotency_key. ``rejected`` raises ErpCommandRejected; refusals
        before acceptance (422, 403, 409 idempotency/version conflict) raise ErpRequestError."""
        payload = command.get("payload")
        if command.get("type") == "packaging_spec.import_release" and not (
            isinstance(payload, Mapping) and isinstance(payload.get("release"), Mapping)
        ):  # ERP 6b0dff2d: the command form is {"release": ...}; use spec_import_command
            raise ErpContractError("import_release_command_needs_release_wrapper")
        _status, result = self._call("POST", self.base_url + COMMANDS_PATH, _json(dict(command)))
        if not isinstance(result, dict) or result.get("command_id") != command.get("command_id"):
            raise ErpRequestError(200, "command_result_invalid", "not this command's result", False)
        refusal = command_refusal(result)
        if refusal is not None:
            raise ErpCommandRejected(result, *refusal)
        return result

    def send_qc_result(self, command: Mapping[str, Any]) -> dict[str, Any]:
        """PL-0520: ``packaging_spec.qc_result``. The answer names the ERP's
        packaging_qc_result record; its verdict is the ERP's (GET packaging-specs/{id})."""
        return self.submit_command(_typed(command, "packaging_spec.qc_result"))

    def send_revision_evidence(self, command: Mapping[str, Any]) -> dict[str, Any]:
        """PL-0521: ``packaging_spec.revision_evidence``, recorded in the ERP audit log as
        source evidence. ``applied`` means logged, never approved."""
        return self.submit_command(_typed(command, "packaging_spec.revision_evidence"))

    def _grant(self, artifact: Mapping[str, Any]) -> dict[str, Any]:
        status, grant = self._call(
            "POST", self.base_url + UPLOAD_REQUESTS_PATH, _json(artifact_upload_request(artifact))
        )
        if not isinstance(grant, dict) or not grant.get("artifact_id"):
            raise ErpRequestError(status, "grant_invalid", "upload grant has no artifact id", False)
        return grant

    def _call(
        self, method: str, url: str, body: tuple[bytes, str] | None, *, bearer: bool = True
    ) -> tuple[int, Any]:
        if _origin(url) not in self._trusted:
            raise ErpContractError("erp_url_host_not_trusted")
        for attempt in (1, 2):
            headers = {"Accept": "application/json"}
            if bearer:
                headers["Authorization"] = "Bearer " + self._token()
            if body is not None:
                headers["Content-Type"] = body[1]
            if _origin(url) == _origin(
                self.base_url
            ):  # ERP's own host only: never a foreign signed upload host
                headers["X-Client-Version"] = self.client_version
                if self.device_id is not None:
                    headers["X-Device-Id"] = self.device_id
            request = urllib.request.Request(
                url, data=None if body is None else body[0], method=method, headers=headers
            )
            status, answer = _exchange(self._opener, request, self._timeout)
            if status in _SUCCESS:
                return status, answer
            if bearer and status == 401 and attempt == 1 and hasattr(self._token, "forget"):
                self._token.forget()  # rotated or revoked token: fetch a new one, try once more
                continue
            raise _error(status, answer)
        raise AssertionError("unreachable")  # pragma: no cover


def _typed(command: Mapping[str, Any], command_type: str) -> Mapping[str, Any]:
    if command.get("type") != command_type:
        raise ErpContractError(f"command_type_must_be_{command_type}")
    return command


def _is_uuid(value: str) -> bool:
    try:
        return str(uuid.UUID(value)) == value.lower()
    except ValueError:
        return False


def _json(body: object) -> tuple[bytes, str]:
    return json.dumps(body, separators=(",", ":")).encode("utf-8"), "application/json"


def _exchange(opener: Opener, request: urllib.request.Request, timeout: float) -> tuple[int, Any]:
    try:
        with opener(request, timeout=timeout) as response:
            status, raw = int(response.status), response.read()
    except urllib.error.HTTPError as error:
        try:
            status, raw = int(error.code), error.read()
        finally:
            error.close()
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise ErpRequestError(0, "unreachable", type(error).__name__, True) from None
    try:
        return status, (json.loads(raw) if raw else {})
    except ValueError:
        return status, {"detail": raw[:200].decode("utf-8", "replace")}


def _error(status: int, answer: Any) -> ErpRequestError:
    retry_default = status >= 500 or status == 429
    if 300 <= status < 400:
        return ErpRequestError(status, "redirect_refused", "ERP answered with a redirect", False)
    if not isinstance(answer, dict):
        return ErpRequestError(status, "http_error", "", retry_default)
    detail = answer.get("detail", answer)
    source = detail if isinstance(detail, dict) else answer
    code = source.get("code") if isinstance(source.get("code"), str) else "http_error"
    message = source.get("message", source.get("detail", detail))
    errors = source.get("errors")
    text = str(message) if not isinstance(message, dict) else json.dumps(message)
    if errors:
        text += " " + json.dumps(errors)[:500]
    retryable = source.get("retryable")
    return ErpRequestError(
        status,
        str(code),
        text,
        retryable if isinstance(retryable, bool) else retry_default,
        str(source.get("correlation_id", answer.get("correlation_id", ""))),
    )


__all__ = [
    "COMMANDS_PATH",
    "ClientCredentials",
    "DEVICES_PATH",
    "ERP_AUDIENCE",
    "ErpClient",
    "ErpCommandRejected",
    "ErpRequestError",
    "FEED_PATH",
    "MFA_ACR",
    "PERSON_LOAD_PLAN_PATH",
    "RELEASES_PATH",
    "SNAPSHOTS_PATH",
    "STEP_UP_MAX_AGE_S",
    "TokenRequestError",
    "UPLOAD_REQUESTS_PATH",
]
