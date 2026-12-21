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

Large files (ERP M60, fmcg-erp-system docs/PACKLAB_ARTIFACT_UPLOAD.md at 6296eef0) go up as a
resumable chunked upload on the same signed URL: GET it for the server offset, PUT chunks in
order with ``Content-Range: bytes N-M/T`` (202 per chunk, 200 READY on the last, 409 +
``Upload-Offset`` on a wrong offset), ask for a fresh grant (same announcement, same artifact)
when the link expires (403), and ``POST <path>/complete`` when every byte is there but the final
answer was lost. The file is read chunk by chunk, never whole.
"""

from __future__ import annotations

import hashlib
import json
import struct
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
FEED_ACK_PATH = "/api/v1/sync/feed/ack"  # contract 1.7.0; cursor since 1.9.0 (ERP INT-N010)
COMMANDS_PATH = "/api/v1/sync/commands"  # service scope commands.write
SNAPSHOTS_PATH = "/api/v1/sync/snapshots"
# ERP M60 upload limits (ECOSYSTEM_ARTIFACT_MAX_BYTES, ECOSYSTEM_UPLOAD_MAX_CHUNK_BYTES defaults)
ARTIFACT_MAX_BYTES = 1024**3
MAX_CHUNK_BYTES = 64 * 1024**2
RESUMABLE_FROM_BYTES = 96 * 1024**2  # "about 100 MB": single PUT below, chunks from here
CHUNK_BYTES = 16 * 1024**2  # ERP recommends 8-32 MB
UPLOAD_IDLE_GRANTS = 4  # fresh links in a row without progress before one upload gives up
UPLOAD_MAX_GRANTS = 400  # hard stop for one call (a link lasts 15 minutes)
# ERP accepts an announcement only when the file name's extension matches the media type
# (fmcg-erp-system app/core/file_types.py MIME at 6296eef0)
MEDIA_EXTENSIONS = {
    "application/pdf": (".pdf",),
    "image/svg+xml": (".svg",),
    "image/png": (".png",),
    "image/jpeg": (".jpg", ".jpeg"),
    "model/step": (".step", ".stp"),
    "model/stl": (".stl",),
    "model/gltf-binary": (".glb",),
    "model/obj": (".obj",),
    "image/vnd.dxf": (".dxf",),
    "application/json": (".json",),
}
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

    _STATUS = {
        "version_conflict": 409,
        "validation_failed": 422,
        "forbidden": 403,
        # ERP raises these as 422 too (BOM proposal checks, contract 1.8.0)
        "not_found": 422,
        "unit_mismatch": 422,
        "packaging_spec_not_approved": 422,
    }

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
        resumable_from_bytes: int = RESUMABLE_FROM_BYTES,
        chunk_bytes: int = CHUNK_BYTES,
        max_artifact_bytes: int = ARTIFACT_MAX_BYTES,
    ) -> None:
        if not 0 < chunk_bytes <= MAX_CHUNK_BYTES:
            raise ErpContractError("erp_upload_chunk_size_invalid")
        if not 0 < max_artifact_bytes <= ARTIFACT_MAX_BYTES or resumable_from_bytes < 1:
            raise ErpContractError("erp_upload_limits_invalid")
        self.resumable_from_bytes = resumable_from_bytes
        self.chunk_bytes = chunk_bytes
        self.max_artifact_bytes = max_artifact_bytes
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

    def upload_artifact(
        self, path: Path, media_type: str, kind: str, *, file_name: str | None = None
    ) -> dict[str, Any]:
        """Announce, then upload one file; returns the contract ``artifact`` with ERP's id.

        ``file_name``: the name announced to ERP (default: the file's own name); an extension
        that does not fit the media type gets one that does, as ERP refuses a mismatch (415).
        Safe to call again after any failure: the ERP answers ``already_stored`` for a digest it
        holds (also when an earlier upload succeeded but its answer was lost)."""
        name = announced_file_name(file_name or Path(path).name, media_type)
        if media_type == "model/gltf-binary":
            problems = glb_view_problems(Path(path))
            if problems:  # ERP stores it but refuses to show it in its 3D viewer
                raise ErpContractError("glb_not_viewable_in_erp: " + ", ".join(problems))
        size = Path(path).stat().st_size
        if size > self.max_artifact_bytes:
            raise ErpContractError("artifact_too_large_for_erp")
        if size >= self.resumable_from_bytes:
            return self._upload_resumable(Path(path), media_type, kind, name)
        data = Path(path).read_bytes()
        artifact = artifact_ref(Path(path), media_type, kind)
        artifact["file_name"] = name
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

    def complete_snapshot(self, snapshot_id: str) -> dict[str, Any]:
        """Contract 1.9.0 (ERP INT-N010): every page of the snapshot is applied and saved. Only
        then does ERP count the snapshot as handed to PackLab (``snapshot_complete_result``);
        410 ``cursor_expired`` when it expired or a restore closed it."""
        sid = urllib.parse.quote(str(snapshot_id), safe="")
        _status, body = self._call(
            "POST", f"{self.base_url}{SNAPSHOTS_PATH}/{sid}/complete", _json({})
        )
        if not isinstance(body, dict):
            raise ErpRequestError(
                200, "snapshot_complete_invalid", "not a snapshot_complete_result", False
            )
        return body

    def ack_feed(self, sequence: int, cursor: str) -> dict[str, Any]:
        """``feed_ack_request``: PackLab applied (and saved) every change up to ``sequence``.
        ``cursor`` is the cursor saved with it; it carries ERP's feed epoch, so an ack from
        before an ERP restore is refused (410) instead of being taken for the new feed."""
        _status, body = self._call(
            "POST",
            self.base_url + FEED_ACK_PATH,
            _json({"sequence": int(sequence), "cursor": cursor}),
        )
        if not isinstance(body, dict):
            raise ErpRequestError(200, "feed_ack_invalid", "not an acknowledgement", False)
        return body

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

    def propose_bom(self, command: Mapping[str, Any]) -> dict[str, Any]:
        """``bom.propose_draft`` (contract 1.8.0). ERP runs an approver's checks when the
        proposal arrives: one no approver could approve raises ErpCommandRejected at once (not
        retryable) with ``packaging_spec_not_approved`` (a packaging line's spec revision is not
        ERP-approved), ``validation_failed``, ``not_found`` or ``unit_mismatch``. Otherwise the
        answer is ``pending_approval``; send the same command again (same idempotency key) to
        read the stored result: still ``pending_approval`` until a person decides, then
        ``applied`` with the DRAFT BOM id as ``record_id``, ``rejected`` with ``forbidden`` (the
        person refused) or ``rejected`` with one of the four codes above (the checks failed when
        the person tried to approve, e.g. the spec is no longer approved)."""
        return self.submit_command(_typed(command, "bom.propose_draft"))

    def send_qc_result(self, command: Mapping[str, Any]) -> dict[str, Any]:
        """PL-0520: ``packaging_spec.qc_result``. The answer names the ERP's
        packaging_qc_result record; its verdict is the ERP's (GET packaging-specs/{id})."""
        return self.submit_command(_typed(command, "packaging_spec.qc_result"))

    def send_revision_evidence(self, command: Mapping[str, Any]) -> dict[str, Any]:
        """PL-0521: ``packaging_spec.revision_evidence``, recorded in the ERP audit log as
        source evidence. ``applied`` means logged, never approved."""
        return self.submit_command(_typed(command, "packaging_spec.revision_evidence"))

    def _upload_resumable(
        self, path: Path, media_type: str, kind: str, name: str
    ) -> dict[str, Any]:
        """ERP M60 resumable upload; returns the contract ``artifact`` once ERP holds it."""
        size, digest = _file_digest(path)
        if size < 1:
            raise ErpContractError("artifact_empty")
        if size > self.max_artifact_bytes:
            raise ErpContractError("artifact_too_large_for_erp")
        artifact: dict[str, Any] = {
            "artifact_id": str(uuid.uuid4()),
            "media_type": media_type,
            "byte_size": size,
            "content_sha256": digest,
            "file_name": name,
            "kind": kind,
        }
        last: ErpRequestError | None = None
        idle = 0
        best = -1  # highest offset ERP has confirmed during this call
        for _round in range(UPLOAD_MAX_GRANTS):
            progress = [best]
            try:
                grant = self._grant(artifact)  # the same announcement: same artifact, fresh link
                artifact["artifact_id"] = str(grant["artifact_id"])
                if grant.get("already_stored") is True:
                    return artifact
                url = urllib.parse.urljoin(self.base_url + "/", str(grant.get("upload_url", "")))
                _check_url(url, allow_loopback_http=self._loopback)
                if _origin(url) not in self._trusted:
                    raise ErpContractError("erp_upload_url_host_not_trusted")
                if self._send_chunks(url, path, size, media_type, progress):
                    return artifact
            except ErpRequestError as error:
                if not error.retryable:
                    raise
                last = error  # expired link or lost network: a fresh grant, then go on
            # only links that moved nothing count towards giving up
            if progress[0] > best:
                best, idle = progress[0], 0
            else:
                idle += 1
                if idle >= UPLOAD_IDLE_GRANTS:
                    break
        raise last or ErpRequestError(0, "upload_incomplete", "no upload progress", True)

    def _send_chunks(
        self, url: str, path: Path, size: int, media_type: str, progress: list[int]
    ) -> bool:
        """Send what the server lacks on one link; True when ERP answered READY.
        ``progress[0]`` is raised to every offset ERP confirms for a chunk sent here."""
        offset = self._server_offset(url, size)
        stalls = 0
        completes = 0  # /complete calls on this link: bounded even if offsets keep moving
        with path.open("rb") as handle:
            while True:
                if offset >= size:  # every byte is there: re-run the final check
                    completes += 1
                    if completes > 3:
                        raise ErpRequestError(
                            409, "upload_stalled", "complete keeps refusing", True
                        )
                    status, answer, headers = self._signed("POST", _complete_url(url))
                    if status in _SUCCESS:
                        return _ready(status, answer)
                    if status != 409:
                        raise _upload_error(status, answer)
                    offset = _offset_header(headers, size)
                    if offset >= size:
                        raise ErpRequestError(
                            409, "upload_offset_invalid", "complete refused", False
                        )
                    continue
                handle.seek(offset)
                chunk = handle.read(min(self.chunk_bytes, size - offset))
                if len(chunk) != min(self.chunk_bytes, size - offset):
                    raise ErpContractError("artifact_changed_while_reading")
                end = offset + len(chunk) - 1
                status, answer, headers = self._signed(
                    "PUT",
                    url,
                    (chunk, media_type),
                    {"Content-Range": f"bytes {offset}-{end}/{size}"},
                )
                if status in _SUCCESS:
                    if end != size - 1:  # only the chunk that reaches T may store the file
                        raise ErpRequestError(
                            status, "upload_ready_early", "READY before end", False
                        )
                    return _ready(status, answer)
                if status == 202:
                    moved = _offset_header(headers, size, answer)
                    if moved > offset:
                        progress[0] = max(progress[0], moved)
                    if moved <= offset:
                        stalls += 1
                        if stalls > 3:
                            raise ErpRequestError(202, "upload_stalled", "no progress", True)
                    else:
                        stalls = 0
                    offset = moved
                elif status == 409:  # wrong offset (or another upload): carry on from the server's
                    if "upload-offset" not in headers:
                        raise ErpRequestError(409, "upload_conflict", "no Upload-Offset", True)
                    offset = _offset_header(headers, size)
                    stalls += 1
                    if stalls > 3:
                        raise ErpRequestError(409, "upload_stalled", "offset keeps moving", True)
                else:
                    raise _upload_error(status, answer)

    def _server_offset(self, url: str, size: int) -> int:
        status, answer, headers = self._signed("GET", url)
        if status not in _SUCCESS:
            raise _upload_error(status, answer)
        if isinstance(answer, dict) and answer.get("byte_size") not in (None, size):
            raise ErpRequestError(status, "upload_size_mismatch", "announced size differs", False)
        return _offset_header(headers, size, answer)

    def _signed(
        self,
        method: str,
        url: str,
        body: tuple[bytes, str] | None = None,
        extra: Mapping[str, str] | None = None,
    ) -> tuple[int, Any, dict[str, str]]:
        """One call on the signed upload link: no bearer, no redirects, every status returned."""
        if _origin(url) not in self._trusted:
            raise ErpContractError("erp_url_host_not_trusted")
        headers = {"Accept": "application/json", **dict(extra or {})}
        if body is not None:
            headers["Content-Type"] = body[1]
        if _origin(url) == _origin(self.base_url):
            headers["X-Client-Version"] = self.client_version
        request = urllib.request.Request(
            url, data=None if body is None else body[0], method=method, headers=headers
        )
        if 300 <= (result := _exchange_full(self._opener, request, self._timeout))[0] < 400:
            raise _error(result[0], result[1])
        return result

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
    status, answer, _headers = _exchange_full(opener, request, timeout)
    return status, answer


def _exchange_full(
    opener: Opener, request: urllib.request.Request, timeout: float
) -> tuple[int, Any, dict[str, str]]:
    """Status, decoded JSON body and lower-cased response headers."""
    try:
        with opener(request, timeout=timeout) as response:
            status, raw = int(response.status), response.read()
            headers = _headers(getattr(response, "headers", None))
    except urllib.error.HTTPError as error:
        try:
            status, raw = int(error.code), error.read()
            headers = _headers(error.headers)
        finally:
            error.close()
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise ErpRequestError(0, "unreachable", type(error).__name__, True) from None
    try:
        return status, (json.loads(raw) if raw else {}), headers
    except ValueError:
        return status, {"detail": raw[:200].decode("utf-8", "replace")}, headers


# ERP's 3D viewer check (fmcg-erp-system frontend/src/lib/artifact_view.ts glbCheck, M60
# INT-127 at 4ce46fc7): compressed geometry/textures load their decoders from a third-party host
GLB_UNVIEWABLE_EXTENSIONS = frozenset(
    {
        "KHR_draco_mesh_compression",
        "EXT_meshopt_compression",
        "KHR_meshopt_compression",
        "KHR_texture_basisu",
    }
)
GLB_VIEW_MAX_JSON_BYTES = 4_000_000


def glb_view_problems(path: Path) -> list[str]:
    """Why ERP's 3D viewer would not show this GLB (empty = it would); the same rules as ERP's
    ``glbCheck``: a binary glTF 2.0 whose header length is the file size, a first JSON chunk of
    at most 4 MB, no Draco/meshopt/KTX2 extension and no buffer or image URI other than
    ``data:``. ERP still stores and offers such a file for download."""
    data = Path(path).read_bytes()
    if len(data) < 20:
        return ["not_a_glb"]
    magic, version, length, chunk, kind = struct.unpack_from("<4sIII4s", data)
    if magic != b"glTF" or version != 2 or length != len(data):
        return ["not_a_glb"]
    if kind != b"JSON" or chunk > GLB_VIEW_MAX_JSON_BYTES or 20 + chunk > len(data):
        return ["not_a_glb"]
    try:  # TextDecoder in the browser drops a UTF-8 BOM
        document = json.loads(data[20 : 20 + chunk].decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError):
        return ["not_a_glb"]
    if not isinstance(document, dict):
        return ["not_a_glb"]

    def listed(key: str) -> list[Any]:
        value = document.get(key)
        return value if isinstance(value, list) else []

    names = {
        e for e in (*listed("extensionsUsed"), *listed("extensionsRequired")) if isinstance(e, str)
    }
    problems = sorted(f"extension:{name}" for name in names & GLB_UNVIEWABLE_EXTENSIONS)
    for key in ("buffers", "images"):
        if any(
            isinstance(item, dict)
            and isinstance(item.get("uri"), str)
            and not item["uri"].startswith("data:")
            for item in listed(key)
        ):
            problems.append(f"external_{key[:-1]}")
    return problems


def announced_file_name(name: str, media_type: str) -> str:
    """``name`` with an extension ERP accepts for ``media_type`` (added when it has another)."""
    allowed = MEDIA_EXTENSIONS.get(media_type)
    if allowed is None:
        raise ErpContractError(f"artifact_media_type_not_allowed: {media_type}")
    name = Path(name).name or "artifact"
    suffix = Path(name).suffix
    if suffix.lower() in allowed:
        return name if len(name) <= 255 else name[: 255 - len(suffix)] + suffix
    return name[: 255 - len(allowed[0])] + allowed[0]


def _ready(status: int, answer: Any) -> bool:
    """A final answer counts only when ERP says the artifact is READY."""
    if isinstance(answer, dict) and answer.get("status") not in (None, "READY"):
        raise ErpRequestError(status, "upload_not_ready", str(answer.get("status")), True)
    return True


def _headers(raw: Any) -> dict[str, str]:
    """Lower-cased response headers; none when the response carries no header object."""
    return {str(k).lower(): str(v) for k, v in raw.items()} if raw is not None else {}


def _file_digest(path: Path) -> tuple[int, str]:
    digest, size = hashlib.sha256(), 0
    with path.open("rb") as handle:
        while block := handle.read(4 * 1024**2):
            digest.update(block)
            size += len(block)
    return size, digest.hexdigest()


def _complete_url(url: str) -> str:
    """``<upload path>/complete`` with the same signed query (ERP M60)."""
    parts = urllib.parse.urlsplit(url)
    return urllib.parse.urlunsplit(parts._replace(path=parts.path.rstrip("/") + "/complete"))


def _offset_header(headers: Mapping[str, str], size: int, answer: Any = None) -> int:
    """The server's committed offset (``Upload-Offset``, else ``received_bytes``), checked."""
    value: Any = headers.get("upload-offset")
    if value is None and isinstance(answer, dict):
        value = answer.get("received_bytes")
    try:
        offset = int(value)
    except (TypeError, ValueError):
        raise ErpRequestError(0, "upload_offset_missing", "no server offset", True) from None
    if not 0 <= offset <= size:
        raise ErpRequestError(0, "upload_offset_invalid", f"offset {offset} of {size}", False)
    return offset


def _upload_error(status: int, answer: Any) -> ErpRequestError:
    """Resumable-upload failures: 403 = expired link (a fresh grant continues); 422/415 =
    ERP discarded the bytes (digest or type), so sending them again cannot help."""
    error = _error(status, answer)
    if status == 403:
        error.retryable = True
    elif status in (413, 415, 422):
        error.retryable = False
    return error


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
    "FEED_ACK_PATH",
    "FEED_PATH",
    "MFA_ACR",
    "PERSON_LOAD_PLAN_PATH",
    "RELEASES_PATH",
    "SNAPSHOTS_PATH",
    "STEP_UP_MAX_AGE_S",
    "TokenRequestError",
    "UPLOAD_REQUESTS_PATH",
]
