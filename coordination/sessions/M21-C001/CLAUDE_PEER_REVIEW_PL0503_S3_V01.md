# CLAUDE_PEER_REVIEW - PR #144 S3-compatible object mirror (PL-0503)

Reviewer: independent Claude reviewer subagent (did not implement). Branch
`feat/pl-0503-s3-object-mirror`, head reviewed `59afcfa6`, base `main` `d30fa6e5`.
These are the reviewer's own findings, not builder/tester claims.

## Verdict: CHANGES_REQUIRED

## Medium
- M1 `object_store.py:195` `fetch_to` uses one fixed partial name `<sha>.fetch`. Two
  concurrent reads of the same locally-missing object (two clients after a restore) share the
  file: the second `open("wb")` truncates it while the first keeps writing at its own offset.
  Each thread's digest is computed over its own stream, so the check passes, but on POSIX the
  first `os.replace` can install a file with a zero hole/truncated content under the
  content address (permanent bad object; backup later refuses it; clients get
  `object_digest_mismatch`). Reproduced on Windows with a two-thread interleaving script:
  thread A fails `PermissionError` on replace/unlink (spurious 503), B wins. Fix: unique
  temp via `tempfile.mkstemp(dir=target.parent, suffix=".fetch")` (the pattern `put_object`
  already uses) and re-check the file after writing; add a concurrent-fetch test.
- M2 `store.py:47` `MAX_UPLOAD_BYTES = 8 GiB` vs `object_store.py:180` single PUT. AWS S3
  rejects single PUTs above 5 GiB (EntityTooLarge). A 5-8 GiB upload is committed locally,
  then every completion/`begin_upload` answers 503 forever: never `already_stored`, client
  retries indefinitely. Either cap uploads at 5 GiB when a mirror is configured (reject at
  `begin_upload` with a clear code) or implement multipart; document the limit.
- M3 `store.py:795-799` `_check_assets` -> `object_path` -> bucket GET runs inside
  `idempotent` (global `RLock` + `BEGIN IMMEDIATE`). Not only after a restore: any editor
  request naming an unknown/bogus SHA now performs a bucket round trip under the global DB
  lock, and with a blackholed bucket each such asset blocks the entire library (all reads
  and writes) for up to `_TIMEOUT_S` = 60 s; a missing multi-GB asset is downloaded under
  the lock. The `ponytail:` note understates this. Fix: in `_check_assets` fetch missing
  assets before entering the transaction (the API path `_command` -> `idempotent` currently
  calls it inside), or only check local presence there and fetch back lazily on read.

## Low
- L1 `object_store.py:162` only `OSError` is mapped; `http.client.HTTPException`
  (`BadStatusLine`, `InvalidURL` for a bad port, `IncompleteRead`) escapes `_request`/
  `read()` and `store._mirror`/`object_path`, so the API answers 500 `internal_error`
  instead of retryable 503, and the connection is not closed. Reproduced: garbage status
  line from bucket -> `BadStatusLine` escapes `LibraryStore.object_path`. Catch
  `(OSError, http.client.HTTPException)` and close the connection.
- L2 `object_store.py:169-172` HEAD answers 403 (not 404) for a missing key when the
  credentials lack `s3:ListBucket` (AWS). A least-privilege Get/Put policy then makes every
  mirror call 503. Document the required permissions (GetObject, PutObject, ListBucket) in
  PL-0516_OPERATIONS or treat 403-on-HEAD as "unknown, PUT".
- L3 The ops note recommends object lock; AWS requires an integrity header (Content-MD5 or
  an `x-amz-checksum-*`) for PUTs to buckets with default retention. Sending a signed
  `x-amz-checksum-sha256` (base64 of the known digest) would make that configuration work;
  otherwise document that object lock is unsupported until tested.
- L4 `object_store.py:109` `url.username` is `''` for `https://:pw@host`, so userinfo
  passes the bare-origin check (operator config only).
- L5 `fetch_to` does not close the response/connection when the write loop raises; sockets
  are released only by GC.
- L6 Session-stripe lock (`store.py:263`) is held during a bucket PUT of up to 8 GiB; uploads
  hashing to the same stripe (1/64) wait. Acceptable, note only.

## Checked and OK
- SigV4: both test vectors are the published AWS S3 "Signature Calculations for the
  Authorization Header (single chunk)" values (GET Object `f0e8bdb8...6bdb41`, PUT Object
  `98ad7217...e108bd`); canonical request, scope, key derivation, sorted lowercase signed
  headers, single (not double) URI encoding for S3, empty query are correct. Signed Host
  equals the sent Host (netloc incl. port); `content-length` signed and sent for PUT.
- Payload hash = object SHA-256, so a real S3 rejects a mismatching body; GET content is
  re-hashed and partial removed on mismatch (tested).
- Secrets: no value in any exception/log/`parser.error`; errors raised `from None`; status
  codes only. https enforced; plain http only with explicit loopback flag. Python 3.12
  `HTTPSConnection` default context verifies certificates. Endpoint is operator config, not
  user input (no SSRF surface).
- Retry convergence: local commit + bucket failure -> 503; retried `put_object` or
  `begin_upload` re-mirrors before `already_stored`; client `server_sync.upload` handles the
  closed-session 404 via a new `begin_upload`. HEAD-then-PUT race is benign (same bytes).
- Backup: `.fetch` partials are skipped by `_OBJECT`; backup still copies local objects only.

## Tests / mutation evidence (reviewer-run)
- `tests/server tests/ci/test_library_backup.py tests/core/test_design_library.py`:
  161 passed (Python 3.12.10, venv, -p no:cacheprovider, absolute basetemp).
- ruff check clean; `ruff format --check` on committed blobs of all 4 Python files clean;
  mypy `server/src/packlab_server` clean.
- Mutations on `tests/server/test_object_store.py`: killed 11/13 (no put_object mirror, no
  begin mirror, no completion mirror, no GET digest check, no HEAD dedupe, unsorted signed
  headers, https check removed, partial cleanup removed, content-length unsigned, HEAD
  404->403, fetch-back removed). Survived: header-value whitespace trimming (no vector with
  extra spaces), quote-safe set change (hex keys/bucket only). Mock bucket verifies
  signatures with the same function, so request canonicalization is only self-consistent;
  the two published vectors anchor the signer. Real bucket remains an external gate.

## V01-R1 (head aa7c5e16) - CHANGES_REQUIRED

Re-review of fix commit `aa7c5e16` (diff `c1a7c05b..aa7c5e16`), reviewer-run evidence only.

### Fix status
- M1 FIXED: `fetch_to` uses `mkstemp(dir, suffix=".fetch")`; `object_path` serializes
  fetches under `_fetch_lock` with an `is_file()` re-check; replace refused while the target
  exists is tolerated; partial removed in `finally`.
- M2 FIXED: `begin_upload` answers 413 `upload_too_large_for_object_store` above 5 GiB when a
  mirror is set (test kills the mutation). `put_object` is bounded by `MAX_OBJECT_BYTES`.
- M3 PARTIALLY FIXED (see R1-M1): `_check_assets` is local-only; prefetch happens before
  `idempotent` only when the command request itself has an `assets` key.
- L1 FIXED (HTTPException caught in `_request`, `fetch_to`, store; response closed).
- L2 FIXED (HEAD 403 -> PUT; `no_list_right` test kills the mutation).
- L3 FIXED as documentation (rights, 5 GiB cap, object lock unsupported).
- L4 FIXED ("@" in netloc refused; mutation killed).

### New findings
- R1-M1 (Medium) `api.py:227-230` + `api.py:152-156`: `_command` prefetches
  `request.get("assets")`, but `PUT /v1/items/{id}/draft` passes
  `{"item": item_id, "draft": body}`, so the assets of a draft update are never prefetched.
  After a restore, updating a draft with a locally-lost asset now answers a permanent
  `404 object_not_found` although the bucket has it (V01 head fetched it). Only `POST
  /v1/items` (request = body) is covered. Fix: prefetch the parsed `_shas(body)` explicitly for
  both routes (e.g. pass assets to `_command`), and add an API-level test for create and
  draft update; the store-level test calls `prefetch` by hand, so the API wiring is untested
  (mutation R7 below survives).
- R1-L1 (Low) `store.py` `prefetch` swallows every `StoreError`, including 503
  `object_store_unavailable`; with the bucket down, a command naming a locally-lost asset gets
  non-retryable `404 object_not_found` instead of retryable 503. Let 503 propagate (ignore only
  400/404).
- R1-L2 (Low) The concurrency test does not pin the lock: removing `_fetch_lock`, removing the
  in-lock re-check, or reverting to a fixed partial name with the lock kept all pass (timing
  dependent, Windows). Behaviour is correct by reading; note only.
- R1-L3 (Low/info) `_fetch_lock` is global: one slow/blackholed bucket download (up to 60 s
  per socket op, up to 5 GiB) delays all other fetch-backs and the API reads/prefetches that
  wait for them; the library DB lock is no longer involved. Marked `ponytail:`; acceptable.

### Evidence (reviewer-run)
- `tests/server tests/ci/test_library_backup.py tests/core/test_design_library.py`: 164 passed.
- ruff check clean; `ruff format --check` on committed blobs of all changed Python files clean;
  mypy `server/src/packlab_server` clean.
- Mutations (tests/server): killed R4 no 5 GiB cap, R5 HEAD-403 not tolerated, R8
  `_check_assets` downloading again, R9 old userinfo check. Survived: R1 fixed partial name
  (lock kept), R2 no `_fetch_lock`, R3 no in-lock re-check, R6 HTTPException not caught in
  `_request` (store catches it too; connection then not closed), R7 API `prefetch` call
  removed, R10 response not closed in `fetch_to`.

## V01-R2 (head 91d808ed) - PASS

Re-review of fix commit `91d808ed` (diff `0730de01..91d808ed`), reviewer-run evidence only.

- R1-M1 FIXED: `_command(..., assets=...)` prefetches outside the library lock; both routes
  that take assets (`POST /v1/items`, `PUT /v1/items/{id}/draft`) pass `assets=_shas(body)`
  (the only `_shas` users in `api.py`). The new API-level test runs a real `PackLabServer` with
  the mock bucket: create 201 and draft update 200 after the local object is lost, then 503
  while the bucket is broken.
- R1-L1 FIXED: `prefetch` re-raises 503; 400/404 are still left to the local check.
- R1-L2 / R1-L3 accepted as documented limits (correct by reading; global fetch lock marked
  `ponytail:`).
- No new findings. Remaining external gate: a real S3/MinIO/Ceph bucket (only a mock bucket
  is tested; object lock with default retention and multipart above 5 GiB are unsupported and
  documented).

Evidence:
- `tests/server tests/ci/test_library_backup.py tests/core/test_design_library.py`: 165 passed.
- ruff check clean; `ruff format --check` on committed blobs of all changed Python files clean;
  mypy `server/src/packlab_server` clean.
- Mutations (all killed by `tests/server/test_object_store.py`): create-route prefetch removed,
  draft-route prefetch removed, `prefetch` swallowing 503, `_command` prefetch disabled.
