# CLAUDE_PEER_REVIEW PL-0510 resumable ERP artifact upload V01

- Reviewer: Claude Code peer reviewer (independent; did not write the implementation, tests or TASKS.md)
- Scope: `git diff 62095d3d..849e799a` on branch `erp-resumable-upload` (core/src/packlab_core/erp_client.py, tests/core/test_erp_resumable_upload.py, TASKS.md)
- Protocol authority (read only): fmcg-erp-system@6296eef0 `docs/PACKLAB_ARTIFACT_UPLOAD.md`, plus server code `backend/app/api/v1/endpoints/ecosystem_imports.py` and `backend/app/services/ecosystem_artifacts.py` read via gh api. No ERP edits.
- Tests run by the reviewer: `pytest tests/core/test_erp_resumable_upload.py tests/core/test_erp_client.py` -> 20 passed (18.35 s), basetemp deleted. Against a local fake ERP only; no live ERP (gate E3). No CI run was inspected.

## Verdict: PASS_WITH_FOLLOWUPS

## Conformance checked against ERP 6296eef0 (OK)
- GET on the signed link, reads `Upload-Offset` (ERP sets it on GET, 202, 200 and the 409 offset error), falls back to `received_bytes`; offset bounded to 0..size.
- `Content-Range: bytes N-M/T` with T = announced size, M = N+len-1; matches ERP `_RANGE` and its checks (`end < total`, length <= 64 MiB).
- 202 per chunk, 200 on the chunk reaching T; 409 + Upload-Offset continues from the server's offset; 409 without the header (claim lock held / already READY) -> retryable -> fresh grant -> `already_stored`.
- `POST <path>/complete` keeps the signed query (`_complete_url`), matching `@public.post("/artifacts/upload/{artifact_id}/complete")`.
- 403 (expired or bad signature) -> fresh grant, same announcement (ERP returns the same artifact by digest); 413/415/422 non-retryable; 3xx refused (no-redirect opener plus explicit check in `_signed`).
- Security: `_signed` never adds Authorization; trust of the origin is checked at grant time and again per call, including /complete; X-Client-Version only to the ERP's own origin; https enforced via `_check_url`.
- Memory: SHA-256 streamed in 4 MiB blocks; at most one chunk (16 MiB default, 64 MiB cap) in memory.
- File change: shrink -> `artifact_changed_while_reading` (not retried); same-size change -> ERP 422, not retried.
- Single PUT path below 96 MiB unchanged; `_exchange` now delegates to `_exchange_full`, which reads `response.headers`; all in-repo custom openers (test_erp_client, test_erp_qc_evidence, test_department_profiles) were looked at; the focused suites pass. tests/server/test_department_profiles.py and test_erp_qc_evidence.py were not run by the reviewer.

## Findings

### F1 MEDIUM - grant budget counts every link, not unproductive rounds
core/src/packlab_core/erp_client.py:391-406. `UPLOAD_GRANTS = 4` caps the total number of links per call, even when each link made progress. ERP links live 15 minutes, so one call can upload for about 60 minutes. Failure scenario: 1 GiB at ~1-2 Mbit/s uplink (a factory line) needs 5-10 links; the call ends with 403 after the 4th, every time. The data survives (ERP keeps parts 24 h and the publisher retries retryable errors), so it is not data loss, but each pass restarts the digest and wastes a grant budget. Follow-up: reset the budget when a round advanced the server offset, or count only rounds without progress.

### F2 MEDIUM - termination and negative paths are untested
tests/core/test_erp_resumable_upload.py. No test covers: the stall guard (lines 444/454), exhaustion of `UPLOAD_GRANTS` (e.g. GET always 403), 409 without `Upload-Offset` (ERP's claim-lock / already-READY answer), 413 on a chunk (the fake's `max_chunk` is never used), a real file shrinking during upload (only a monkeypatched digest), 403 on GET, and 3xx on the signed link. Removing the stall counters or the round limit would not fail any test. Follow-up: add these to the fake ERP.

### F3 LOW - a 200 on a non-final chunk is taken as success
core/src/packlab_core/erp_client.py:438. Any 200/201 on a PUT returns True without checking that the chunk ended at size-1 or that the body says `READY`. ERP only answers 200 on the final chunk, so this is only a risk with a misbehaving proxy or a later ERP change, but the client would then report an artifact as stored when it is not.

### F4 LOW - grant failures are not retried in the resumable loop
core/src/packlab_core/erp_client.py:392. `_grant` sits outside the try, so an unreachable/5xx on upload-requests ends the call at once, while the module docstring says a lost network "asks for a fresh grant". Acceptable because the publisher retries retryable errors, but the doc and the behaviour differ.

### F5 LOW - TASKS.md note names the wrong PR/commit
TASKS.md:1099 says "PR #194 merged (62095d3d)". 62095d3d / #194 is PL-0530 (Mask Correction); this change is the unmerged commit 849e799a. The note also reads as merged before review. Fix the reference when the PR exists.

### F6 LOW - limits not validated / not applied on the small path
core/src/packlab_core/erp_client.py:232-234. `resumable_from_bytes` and `max_artifact_bytes` are not checked (0 or negative accepted); `max_artifact_bytes` is only applied on the resumable path. Harmless with the defaults (96 MiB < 1 GiB).

### P1 HIGH, PRE-EXISTING, OUTSIDE THIS DIFF - publisher announces a file name without extension
server/src/packlab_server/erp_publisher.py:154 uploads `store.object_path(sha)`, whose name is the 64-hex digest (store.py:374). Both `artifact_ref` and `_upload_resumable` announce `file_name = path.name`. ERP 6296eef0 `request_upload` calls `_ext_for(file_name, media_type)`, which answers 415 when the extension does not map to the media type, so (by reading the code, not executed against ERP) every artifact the publisher announces would be refused on both the single and the resumable path. The `file_name` override at erp_publisher.py:157 comes after the upload. Not caused by PL-0510 and not blocking it; recommend a separate fix (announce the artifact's real file_name) and a test against ERP's extension rule.

## Limits
Fake ERP only; no live ERP, no CI artifacts inspected; server-side suites using ErpClient were not run by the reviewer; P1 established by source reading only.
