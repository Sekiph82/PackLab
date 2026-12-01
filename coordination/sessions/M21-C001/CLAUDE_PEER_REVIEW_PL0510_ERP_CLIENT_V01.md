# CLAUDE_PEER_REVIEW PL-0510 ERP client V01

- Reviewer: Claude (independent peer and security review subagent). These are my own findings; this is not a builder/tester report, a CHATGPT_AUDIT or a CODEX_PEER_REVIEW.
- PR: https://github.com/Sekiph82/PackLab/pull/85, head `a73855159c59450e59903d772f314997a89ec92c` (origin/feat/pl-0510-erp-client), diff against origin/main: `core/src/packlab_core/erp_client.py` (+221), `tests/core/test_erp_client.py` (+201).
- ERP reference: Sekiph82/fmcg-erp-system HEAD `752ea0fe43b67385a9af1aa9ac01410a4cd5a5b6`, read with `gh api`: `backend/app/api/v1/endpoints/ecosystem_imports.py`, `backend/app/services/ecosystem_artifacts.py`, `ecosystem_identity.py`, `packaging_import.py`, `formula_import.py` (`_err`), `ecosystem_contract.py` (`validate`), `backend/app/core/exception_handlers.py`.

## VERDICT: CHANGES_REQUIRED

Findings 1 and 2 are security and correctness defects that I reproduced. Findings 3 to 5 should be fixed in the same change. The rest are low or advisory.

## Tests run (by me)

- `PYTHONPATH=core/src .venv\Scripts\python.exe -m pytest tests/core/test_erp_client.py tests/core/test_erp_contract.py -q` gives 60 passed in 3.5 s.
- `ruff check` on both files: clean.
- A separate probe script (scratchpad only, not in the repo) ran against a loopback server. Results:
  - A 307 on POST packaging-releases returned `(False, {"detail": "moved"})`, which looks like an idempotent repeat.
  - A 302 on POST was followed as a GET to another host (`localhost` instead of `127.0.0.1`) with `Authorization: Bearer SECRET-TOKEN` and returned `(False, {"landing": True})`.
  - A grant with an absolute `upload_url` on another host got the PUT with the Bearer token.
  - A 401 called `forget()` but raised `retryable=False`.
  - A real-shape 422 put the str() of the `detail` dict into the message.

## What matches the real ERP

- Routes and methods are correct: POST `/api/v1/ecosystem/packaging-releases`, POST `/api/v1/ecosystem/artifacts/upload-requests`, PUT `/api/v1/ecosystem/artifacts/upload/{id}?exp&sig`.
- The PUT does need the Bearer token. The upload route depends on `require_service_scope("artifacts.write")` and also checks the HMAC exp/sig, so sending Authorization is correct. The ERP does not read the PUT Content-Type; it streams `request.stream()` and checks size, SHA-256 and content magic. Sending the declared media type is harmless.
- X-Device-Id is not needed for service calls. In `ecosystem_identity.resolve` the device is only checked on the human IdentityLink path, and an azp/client_id ServiceAccount with no link becomes a service principal. The client correctly sends no device header.
- Audience `povu-erp-api` matches `IDP_API_AUDIENCE`. The requested scopes `packaging_release.import artifacts.write` match `SERVICE_SCOPES`.
- Status 201 means created and 200 means an idempotent repeat on release_id. This matches `import_packaging_release`. already_stored grants come back as 201 in both the real ERP and the mock.
- Connection errors are mapped to retryable=True with only the exception type name and `from None`. Token request refusal does not echo the IdP body or the secret. `repr(ClientCredentials)` hides the secret.
- The token cache is guarded by a lock, so there is a single concurrent fetch. ErpClient has no other mutable state, so it is thread-safe.
- `_check_url` needs https plus a host. Plain http is allowed only for 127.0.0.1, localhost or ::1, and only with the explicit flag. The default urllib TLS context verifies certificates.

## Findings

### 1. HIGH (security/correctness): 3xx responses count as success, and urllib redirects forward the Bearer token
erp_client.py:170-176 (`_send`) and :182-195 (`_exchange`).

- `_send` only treats status >= 400 as an error.
- `urllib.request.urlopen` uses HTTPRedirectHandler. That handler follows 301/302/303 on POST as a GET and copies every non-content header, including Authorization, to the new Location. It does this with no https check (an https-to-http downgrade is allowed) and no same-host check.
- A 307/308 on POST or PUT is raised as HTTPError, which `_exchange` turns into (307, body), which `_send` returns as success.

Reproduced:
- A misrouted or redirecting ERP or proxy (FastAPI redirect_slashes 307, an http-to-https or load-balancer 301/302) makes `import_packaging_release` return (False, ...). That is the "already imported" answer, but nothing was imported.
- A 3xx on the artifact PUT makes `upload_artifact` return the artifact as uploaded while the ERP row stays PENDING.
- A 302 Location on another host or in plain http receives the service token.

Fix: build the opener with a redirect handler that refuses redirects (`urllib.request.build_opener(NoRedirect)` whose `redirect_request` returns None), and accept only the expected statuses (200/201 for POST, 200 for PUT). Treat any other status as ErpRequestError. Add tests for 302 and 307.

### 2. HIGH (security): the grant upload_url is not tied to the ERP origin, so the Bearer token goes to any https host
erp_client.py:146-157.

- The real ERP returns an absolute URL: `signed_url()` builds it from ECOSYSTEM_PUBLIC_BASE_URL, default https://erp.povu.example.
- The client only checks that it is https and then sends `Authorization: Bearer <service token>` to that host. Reproduced with a foreign host.
- The token carries packaging_release.import and artifacts.write for the company. It would leak to whatever host a misconfigured ECOSYSTEM_PUBLIC_BASE_URL, a compromised ERP response or a proxy-injected grant names. This is a token-exfiltration/SSRF-ish pivot.

Fix: require (scheme, hostname, port) of the resolved URL to equal base_url, or to be in an explicit, configurable upload-origin allowlist (the public ERP URL may legitimately differ from an internal base URL). Refuse otherwise, before calling `self._auth()`. Add a negative test.

### 3. MEDIUM: a 401 clears the cached token but the error is retryable=False
erp_client.py:173-175, :211.

After a token is rotated or revoked, `forget()` runs but `_error` marks 401 as non-retryable. A caller that follows `retryable` gives up, even though the next call would get a fresh token and succeed. Fix: retry the request once with a fresh token after a 401 when the token source supports `forget`, or at least set retryable=True for that case. Add a test where the mock rejects the first token. The current tests never cover the 401-then-recover path.

### 4. MEDIUM: the mock differs from the real ERP in ways that hide findings 1 to 3 and the error mapping

| Mock (test_erp_client.py) | Real ERP |
| --- | --- |
| upload_url is relative (:92) | Always absolute (`ecosystem_artifacts.signed_url`) |
| Digest mismatch returns 422 validation_failed (:97-109) | `packaging_import` returns **409 digest_mismatch** |
| Errors carry a top-level `retryable` | The ERP envelope (`exception_handlers.http_exception_handler`) never includes `retryable`. It is {error, code, detail, path, correlation_id}, and detail is often a dict {code, message[, errors]}. |
| PUT checks nothing but the hash (:116-128) | Also checks the HMAC exp/sig (403), size cap (413), content type and magic (415), and returns 409 if the artifact is already READY |
| Request validation is not modelled | Request side returns 415 for an extension/type mismatch, 413 over ECOSYSTEM_ARTIFACT_MAX_BYTES, and 409 for a digest announced with another size or type |
| No company or approval checks | 403 company_mismatch, 422 not_approved, 409 release_conflict |

The honest "MOCK, not the real ERP" labelling is in place (module docstring of the test and reason "MOCK test"). But the mock should at least return absolute URLs, the real envelope shape (no retryable, dict detail) and real status codes for the paths the client handles.

### 5. MEDIUM: a lost PUT response cannot be recovered
erp_client.py:149-158.

If the PUT succeeds on the ERP but the response is lost (timeout), the retry asks for a new grant. That works, because the ERP answers already_stored. But a retry of the PUT alone gets 409 ("already stored; an upload link is used once"), which surfaces as a non-retryable failure. Recommend treating a 409 on PUT as "re-request the grant and accept already_stored", or documenting that callers must retry `upload_artifact` as a whole.

### 6. LOW: the error message for the real envelope is a stringified dict
erp_client.py:198-205.

The real ERP always sends a top-level `code`, so the first branch runs and detail=str(answer["detail"]) becomes a Python dict repr (reproduced). Prefer detail["message"] when detail is a dict. Keep the `errors` list and the correlation_id as attributes on ErpRequestError for operations and support. The correlation_id is currently dropped.

### 7. LOW: the whole file is loaded into memory twice
erp_client.py:137,149 with erp_contract.artifact_ref:332.

The file is read once for hashing and again for the PUT, with up to 200 MB (the ERP cap) in memory at once. Only len() is rechecked, so a same-size edit between announce and PUT is caught only by the ERP 422. Suggest hashing and uploading from the same bytes (or streaming from a file object with Content-Length) and checking the SHA-256, not just the size.

### 8. LOW: IdP compatibility
erp_client.py:83-97.

- The client always uses client_secret_post with an Auth0-style `audience` form field. Keycloak ignores `audience` (it needs an audience mapper). Entra ID needs scope=api://.../.default and rejects custom scopes.
- On failure, the token refusal hides the OAuth `error` code (invalid_client, invalid_scope), which is not secret and is needed for diagnosis.
- The token request uses the fixed 30 s default timeout, not the client timeout_s.

Advisory: make the auth method configurable, keep the OAuth error code in the exception, and pass a timeout.

### 9. LOW: secret exposure through dataclass helpers
erp_client.py:56-77.

__repr__ is overridden, but dataclasses.asdict()/astuple() and the generated __eq__ still expose or compare client_secret. Consider field(repr=False, compare=False) or a plain class. HTTPError objects in `_exchange` are read but never closed (minor).

### 10. INFO (ERP side, out of scope for this PR)
- `packaging_import.import_release` does not check that the referenced artifact ids are READY. Combined with finding 1, a release could reference a never-stored artifact.
- `ecosystem_identity.resolve` falls back to all of the service account scopes when the token scope claim intersects to nothing (`granted or set(sa.scopes)`).

Both belong to the ERP repository and are recorded here for the coordinator only.

## Test-quality notes

- The tests are not tautological. They use a real loopback HTTP server and check stored bytes, idempotency, token caching, the Bearer header on every request, 422 mapping, no secret in the token-refusal message, the https requirement, and that an unreachable server is retryable.
- Negative paths not covered: 3xx, a grant on a foreign host, 401 then recovery, PUT 409/403/413/415, the real envelope shape, and non-loopback http hosts with the flag set (e.g. http://10.0.0.1).

## Limits

- I tested against the PR mock and my own loopback probe only. I made no calls to a real ERP or IdP.
- I did not check CI Actions results for this PR.
- I made no repository edits.
