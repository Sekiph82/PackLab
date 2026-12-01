# CLAUDE_PEER_REVIEW PL-0510 ERP client V02

- Reviewer: Claude (independent peer and security review subagent). These are my own findings; this is not a builder/tester report, a CHATGPT_AUDIT or a CODEX_PEER_REVIEW.
- PR: https://github.com/Sekiph82/PackLab/pull/85, new head `49e1945b8b71387e52e1c9ead909a5235d3d63d4` (origin/feat/pl-0510-erp-client, same as the worktree HEAD).
- Diff against origin/main:
  - `core/src/packlab_core/erp_client.py` (+285)
  - `tests/core/test_erp_client.py` (+277)
  - `coordination/sessions/M21-C001/CLAUDE_PEER_REVIEW_PL0510_ERP_CLIENT_V01.md`: the V01 evidence, preserved by the coordinator.
- ERP reference: Sekiph82/fmcg-erp-system `752ea0fe43b67385a9af1aa9ac01410a4cd5a5b6`. Same files as in V01, plus `backend/app/core/config.py`, `backend/tests/test_m57_artifact_storage.py` and `docs/audits/POVU_CROSS_REPO_INTEGRATION_AUDIT.md`.

## VERDICT: PASS_WITH_FINDINGS

All HIGH and MEDIUM findings from V01 are fixed, and I verified each fix with tests and my own probes. Only LOW and INFO items remain, and none of them blocks the merge.

## Checks run (by me)

- `pytest tests/core/test_erp_client.py tests/core/test_erp_contract.py -q`: 64 passed.
- `ruff check`: clean.
- `ruff format --check` with the CI option `format.line-ending = auto` (the form used in windows-python-quality.yml): already formatted.
  - Without that option, ruff reports the files as needing reformatting. That is only CRLF in the worktree checkout, not a real formatting problem.
- `mypy core/src/packlab_core/erp_client.py`: no issues.
- My V01 probe, re-run on the new code:
  - A 307 on POST now raises `307 redirect_refused`.
  - A 302 on POST raises `302 redirect_refused`, and no GET follows.
  - A grant naming a foreign host raises `erp_upload_url_host_not_trusted` before any PUT.
- My new V02 probe (scratchpad only, not in the repo), against a loopback server that returns the real ERP envelope:
  - A 401 on both attempts: the client fetches a fresh token once (T1, then T2), then raises 401 with `retryable=False` and `correlation_id` `c401`. There is no retry loop.
  - The real 422 envelope gives `code=contract_validation_failed`, `correlation_id` `c422`, and the detail is the message plus the JSON `errors` list.
  - A PUT that gets 409 inside one `upload_artifact` call re-requests the grant, accepts `already_stored`, and returns the artifact id.
  - A 302 on the token endpoint raises `302 token_refused`, is not followed, and does not include the secret.
  - `http://10.0.0.1` is refused even with the loopback flag.
  - `repr(ClientCredentials)` does not contain the secret.

## V01 findings: status

| V01 | Status | Evidence |
| --- | --- | --- |
| 1 HIGH redirects / 3xx success | FIXED | `_NoRedirect` opener (erp_client.py:58-63) is the default for both the token and ERP calls. Only `_SUCCESS = (200, 201)` counts as success (:224), and 3xx gives `redirect_refused` (:256-257). Covered by the test `test_redirects_are_refused...` and by my probe. |
| 2 HIGH token to a foreign upload host | FIXED | `_trusted` = the base origin plus explicit `upload_origins` (:164-166). It is checked in `upload_artifact` (:190) and again in `_call` before the token is fetched (:210). Tested in both directions: refused for a foreign host, accepted when the origin is allowlisted. |
| 3 MED 401 non-retryable | FIXED | `forget()` plus exactly one retry (:226-228). Tested with a rotated token (`tokens_issued == 2`). |
| 4 MED mock fidelity | MOSTLY FIXED | The mock now returns an absolute upload URL, 409 `digest_mismatch`, no `retryable` field, 409 on a second PUT, and a lost PUT answer. What remains is in finding 2 below. |
| 5 MED lost PUT answer | FIXED | The 409 on PUT re-asks the grant (:183-198), and the docstring tells callers they can retry. The 502 lost-answer path is tested. The in-loop 409 path is verified by my probe only (finding 3 below). |
| 6 LOW error mapping | FIXED | A dict detail gives code, message, errors and `correlation_id` (:254-275). Verified against the real envelope by my probe. |
| 7 LOW read and hash | FIXED (correctness) | Bytes are read once and their SHA-256 must equal the announced digest (:179-182). Peak memory is still about twice the file size (finding 4 below). |
| 8 LOW IdP | PARTLY | The OAuth `error` code is kept (only if it is an identifier) and the token timeout is configurable. The docstring claim is not supported (finding 1 below). |
| 9 LOW dataclass secret | FIXED | Plain class, name-mangled private secret, no generated `__eq__`/`asdict`, and `HTTPError` is closed (:242-245). The secret is still reachable through `vars()`, which is acceptable. |

## Remaining findings (V02)

### 1. LOW: the docstring claims an IdP style that the ERP does not document
erp_client.py:81-82.

The docstring says `client_secret_post` with an `audience` field is what the ERP IdP "expects". The ERP does not name or require any IdP. `ecosystem_identity.verify_idp_token` takes the issuer from the company's active SSO configuration (RS256/ES256 via JWKS). It requires only `aud == IDP_API_AUDIENCE` (povu-erp-api), `exp/iat/iss/sub`, and an `azp` or `client_id` that matches an active ServiceAccount. The ERP's own `docs/audits/POVU_CROSS_REPO_INTEGRATION_AUDIT.md:260` notes that the ERP issues no client credentials.

So `client_secret_post` with `audience` fits Auth0, Okta custom auth servers and similar. Other IdPs differ:
- Keycloak ignores `audience` and needs an audience mapper.
- Microsoft Entra ID rejects custom scopes (it needs `<App ID URI>/.default`), sets `aud` to the App ID URI, and puts app permissions in `roles`, not `scope`.
- Google offers no client-credentials grant.

Recommendation:
- Reword the docstring to "Auth0-style client_secret_post; the ERP only checks aud/azp".
- Let `audience=None` omit the field. `scope` is already configurable.
- Real IdP interoperability stays an external gate: no real IdP was exercised.

### 2. LOW: the mock still uses a simpler error shape than the real ERP
test_erp_client.py:3-6, 64, 117-140.

The mock replies in the plain FastAPI form `{"detail": ...}`. The real ERP registers `exception_handlers.http_exception_handler`, so every error is `{"error", "code", "detail", "path", "correlation_id"}`, with a slug code even when `detail` is a string.

Because of this, the suite never checks `correlation_id` or the top-level-code path. The test docstring calls the mock shape FastAPI errors, which is accurate for plain FastAPI but not for this ERP. My probe shows the client handles the real envelope correctly. Recommend having the mock emit the real envelope.

### 3. LOW: the in-call 409-on-PUT recovery branch has no test
erp_client.py:195-198.

`test_a_lost_put_answer...` reaches recovery through a 502 followed by a second `upload_artifact` call by the caller. It never reaches the in-loop 409 branch. My probe verified that branch works. Recommend one test, for example a mock flag that stores the bytes and then answers 409.

### 4. LOW: peak memory is about twice the file size
erp_client.py:179-180 with erp_contract.artifact_ref:332.

`artifact_ref` reads its own copy of the file while `data` is still held. This is acceptable under the 200 MB ERP cap. Streaming would only be needed if the cap grows.

### 5. INFO: an explicit default port is not treated as the same origin
`_origin` keeps port None for https://erp.example but 443 for https://erp.example:443, so these two count as different origins. The client fails closed (it refuses), so this is safe, but a grant URL with an explicit :443 would be refused. Normalising the default port would fix it.

### 6. INFO (ERP side, unchanged from V01, outside this PR)
- `packaging_import.import_release` does not check that the referenced artifacts are READY.
- `resolve` falls back to all of the service account scopes when the token `scope` claim does not match (with Entra, the claim is `roles`, so this fallback always applies).

## Security summary

- No redirect following, and no 3xx is ever treated as success.
- The token goes only to the base origin or explicitly allowlisted origins, and the check runs before the token is fetched.
- HTTPS is enforced. Loopback http is allowed only with the explicit flag and only for 127.0.0.1, localhost or ::1.
- TLS uses the default verifying context.
- The secret is not in repr or exceptions, and the OAuth error code is allowed only if it is an identifier.
- The 401 retry is bounded to one attempt.
- The token fetch is serialised by a lock, and `ErpClient` has no other mutable shared state.
- Connection errors carry only the exception type name, chained `from None`.

## Limits

- Everything was tested against the PR mock and my own loopback probes. I made no calls to a real ERP or IdP. The MOCK-only labelling in the tests is honest.
- I did not check CI Actions results for this head.
- I made no repository edits.
