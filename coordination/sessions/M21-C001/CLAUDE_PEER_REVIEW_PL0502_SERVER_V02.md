# CLAUDE_PEER_REVIEW - PL-0502 PackLab Server first slice - V02

Reviewer: independent Claude peer reviewer (did not author the code or TASKS.md).
Date: 2026-11-30. Scope: `feat/pl-0502-packlab-server` HEAD `bf28370c` (fix `aeea8fd1` plus a merge of origin/main), compared with the V01 head `e5817c3b`.
Method: the shared worktree had been switched to `feat/pl-0496-carton-ui` by another session, so I did not check anything out. I extracted the branch HEAD with `git archive` into my scratchpad and ran tests and probes there. No repo files were changed.

## Verdict: CHANGES_REQUIRED (one residual, narrow, of the F1 class)

All V01 findings are addressed except one remaining keep-alive desync path: requests that succeed without reading their body (R1). The fix is small. Everything else re-verified PASS.

## Evidence I gathered myself
- `pytest -q tests/server` on HEAD: 13 passed. `ruff check server tests/server`: clean. `mypy server`: no issues (5 files).
- Re-run in the dedicated detached worktree `.claude/worktrees/pl0502-review` (HEAD confirmed `bf28370c`, the same SHA as my archive): `pytest tests/server tests/ci/test_windows_python_quality_workflow.py` gave 16 passed.
- PR #74 CI at HEAD: only the signing-material scan was reported (pass); "Locked Python quality" was not reported when I checked. NOT_VERIFIED.
- Scratch probes (outside the repo) against a live server, plus direct store probes. Results below.

## Re-verification of V01 findings
- F1 refused-request desync: FIXED for 4xx/5xx. 401 and 403 with a smuggled body now produce exactly one response plus Connection: close. Content-Length `abc` gives 400. Transfer-Encoding chunked on POST gives 400. A short body gives `body_truncated` (or a 60 s timeout).
- F2 atomic idempotency: FIXED.
  - Nested `_tx` analysis:
    - `_lock` is now an RLock, and `_depth` is only read or written while holding it.
    - The outer `_tx` (in `idempotent`) issues BEGIN IMMEDIATE; the inner `_tx` (in the command) joins it and only decrements depth.
    - Any exception in the inner block propagates to the outer block, which runs ROLLBACK and resets depth to 0.
    - `get_item` re-enters the RLock and reads uncommitted own writes on the same connection, so the stored response matches the committed state.
  - Probes:
    - a StoreError after `create_item` inside `run()` leaves no item and no feed event, and the key can be reused afterwards;
    - ZeroDivisionError inside `run()` also rolls back, with depth back to 0;
    - the replay path commits cleanly (`in_transaction` False);
    - the lock is free afterwards.
  - Deadlock: with `_commands` removed there is a single reentrant lock, so lock-order deadlock is impossible. Stress test: 16 threads x 64 create/checkout/draft/feed/release sequences returned only 200/201, with no hang.
  - 8 concurrent same-key creates: 1 item, 8 identical 201 responses.
- F3: FIXED. METRIC_VERIFIED gives 409 `metric_verified_needs_evidence` (store.py RELEASABLE_METRIC_STATUSES).
- F4: ADDRESSED. The ADR wording no longer claims packlab_core reuse in this slice. TASKS.md at HEAD keeps PL-0502, PL-0504 and PL-0506 unchecked. Container deployment, HTTPS evidence and per-user drafts are still open in those tasks.
- F5: FIXED. The draft digest is `{"item": item_id, "draft": body}`, and a cross-item replay gives 422 (tested).
- F6: FIXED. A string, list or bool `ttl_s` gives 400. A JSON NaN gives 400 `invalid_json`.
- F7: FIXED. Warehouse sees version, checked_out_by and head_revision as null. Observing a draft-only item gives 404.
- F8: PARTLY FIXED as stated:
  - short read gives 400;
  - handler timeout is 60 s;
  - the temp file is cleaned up;
  - `os.replace` racing a reader is tolerated when the target already exists;
  - the Server header is now `packlab-server` (with a trailing space, cosmetic);
  - 256 MB in-memory uploads remain deferred to PL-0503.
- LIKE visibility: still sound. Warehouse gets 404 for an asset present only in a newer draft of a released item, and 200 for the released asset.

## New / residual findings

R1. MEDIUM (security) - Successful requests that do not read the body still desync the connection.
`server/src/packlab_server/api.py` `_dispatch`/`_route`: GET routes (`/health` without auth, `/v1/items`, `/v1/items/{id}`, `/v1/feed`, `/v1/objects/{sha}`) never call `_raw`, so a Content-Length body is left unread. The response is 200, so `_send` keeps the connection alive, and the body is parsed as the next request.
Probe output for `GET /v1/items` with `Content-Length: N` and a body holding `GET /v1/feed ...`: two `HTTP/1.1 200 OK` responses on one connection (`{"items": []}` then the feed page).
Because `/health` needs no token, any unauthenticated client can inject an extra response into a reused proxy-to-server connection. That is response-queue poisoning when the reverse proxy forwards GET bodies, which nginx and others do.
`Transfer-Encoding` on a GET is likewise not refused, because the check sits inside `_raw` only.
Fix: in `_dispatch`, before routing, refuse with 400 (which closes the connection) any request that carries Transfer-Encoding, or a non-zero Content-Length on a method that does not read a body. Alternatively, set `close_connection = True` whenever the declared body was not fully consumed.
Add a test: GET /health and GET /v1/items with a smuggled body each give exactly one response.

R2. LOW - A failed COMMIT leaves the connection inside a transaction.
`store.py` `_tx`: the COMMIT sits in the `else:` branch, outside the `except BaseException` ROLLBACK. If COMMIT raises (disk full, I/O error), `_depth` is reset but SQLite stays in an open transaction, and every later BEGIN IMMEDIATE fails until restart.
Fix: on a COMMIT exception, run ROLLBACK (guarded) before re-raising.

R3. INFO - My uncommitted V01 review file `coordination/sessions/M21-C001/CLAUDE_PEER_REVIEW_PL0502_SERVER_V01.md` is now committed on this branch (via the fix/merge). That is the coordinator decision to make; the content matches what I wrote. Write failures to a client that has gone away print a ConnectionAbortedError traceback to stderr through `handle_error`. It contains no token or body, so it is harmless.

## Required before CLAUDE_PEER_AUDITED_PASS
Fix R1 with a test. R2 is recommended. PR CI green at the final HEAD. PL-0502/0504/0506 stay unchecked until their remaining scope exists.
