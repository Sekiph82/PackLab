# CLAUDE_PEER_REVIEW - PL-0502 PackLab Server first slice - V01

Reviewer: independent Claude peer reviewer (did not author the code or TASKS.md).
Date: 2026-11-30. Scope: branch `feat/pl-0502-packlab-server`, head `e5817c3b`, PR #74, diff vs merge-base `85158ae4`.
Note: the branch is behind `origin/main` (`3a4f2a8f`, PR #72 tracker commit). No files overlap, but it must be updated before acceptance.

## Verdict: CHANGES_REQUIRED

Design is sound and small (stdlib, one writer, feed in the same transaction, hashed tokens, hex-only object paths). Two defects need a fix before the PR merges (F1, F2). F3 is an honesty gate on the release metric status. PL-0502 as worded in TASKS.md cannot be ticked from this slice alone (F4).

## Evidence I gathered myself
- `pytest -q tests/server tests/ci/test_windows_python_quality_workflow.py` -> 11 passed (local venv, Python 3.12.10).
- `ruff check server tests/server` -> clean; `mypy server` -> no issues (5 files).
- Scratch probes outside the repo (not committed): HTTP probes against a live `PackLabServer` on 127.0.0.1, plus direct store probes.
- PR #74 CI: "Locked Python quality" was PENDING when I checked, signing scan passed. CI result: NOT_VERIFIED.
- Full repository regression suite: NOT_VERIFIED by me. The diff only adds `server/src` to pythonpath/mypy/ruff/setuptools, so the risk is low.

## Findings

1. MEDIUM (security) - HTTP/1.1 keep-alive desync: rejected requests leave their body unread and it is parsed as the next request.
   `server/src/packlab_server/api.py:42` (protocol_version HTTP/1.1), `:63` (auth before body read), `:105` and `:121` (`_need` before `_raw`/`_json`), `:196-198` (413 raised without draining).
   Probe: a POST /v1/items with no token whose body is `GET /v1/items HTTP/1.1 ... Authorization: Bearer <warehouse>` returns 401 and then a second `200 {"items": []}` on the same connection. The same happens after 403 (warehouse POST) and after 413 (the 10 MB+ JSON probe ended in a client connection abort). Content-Length `abc` gives 500. Transfer-Encoding chunked is ignored, so chunk bytes become request lines. Behind a reverse proxy that reuses upstream connections, this is a request-smuggling/response-desync primitive.
   Fix: set `self.close_connection = True` on every error response (or always), reject Transfer-Encoding, and return 400 for a non-integer or negative Content-Length. Add a regression test.

2. MEDIUM (correctness) - The idempotency record is not atomic with the command.
   `server/src/packlab_server/store.py:167-172`: `run()` commits its own `_tx`, then the idempotency row is inserted by a separate autocommit statement. A crash or kill between the two means a retry with the same key runs again: `create_item` gives a duplicate item, observations give a duplicate observation, and draft/release give a 409 instead of the original answer. This breaks the ADR-0006 guarantee that every write is a command with an Idempotency-Key, which the PL-0505 durable queue will depend on.
   Fix: insert the idempotency row inside the same BEGIN IMMEDIATE transaction as the mutation.
   In-process concurrency is correct: 8 concurrent same-key creates produced 1 item and 8 identical 201 responses (probed).

3. MEDIUM (honesty vs mandate) - Any design user can self-assert METRIC_VERIFIED on release with no evidence.
   `store.py:24`, `store.py:229-233`, `api.py:138-152`. Probe: release with `metric_status="METRIC_VERIFIED"` and no calibration, scale or uncertainty reference was accepted and is shown to warehouse. ADR-0006 correctly states release is not approval. But the mandate (estimates/unknown data never authorize manufacturing; strict scale/physical calibration) and repo policy (no fabricated measurement status) need METRIC_VERIFIED to be backed by evidence.
   Fix: refuse METRIC_VERIFIED until PL-0510 adds evidence fields (calibration id, uncertainty, source digest), or store it explicitly as a declared, non-verified status and document that consumers must not treat it as verified. Add a test.

4. MEDIUM (scope) - PL-0502 acceptance text is only partly delivered.
   TASKS.md on origin/main (PL-0502 line) requires:
   - reuse of `packlab_core`: there is no import anywhere in `server/src`, although ADR-0006 line 16 claims it;
   - HTTPS: delegated to the reverse proxy, which is acceptable, but it is undocumented beyond the ADR and untested;
   - portable container deployment: absent (no Dockerfile or compose);
   - configurable URLs/secrets: present (CLI/env in `__main__.py`).
   Never exposing the capture receiver holds: separate package, no studio import.
   Recommendation: keep PL-0502 unchecked, record this as partial evidence, or split the remainder explicitly. The slice also implements parts of PL-0504 (expected_version, idempotency, checkout) and PL-0506 (roles), but per-user drafts are not implemented: there is one shared draft per item (`store.py:196-227`). Do not tick those tasks from this slice.

5. LOW - The idempotency digest can be overridden by the body.
   `api.py:126`: the digest dict `{"item": item_id, **body}` lets a body key `item` replace the path item id. Probe: the same key and a body containing `"item": "X"` sent to item A and then item B replayed the item A response for B (200, B left unchanged). This only affects the same principal, so it is not a privilege issue.
   Fix: nest the body (`{"item": item_id, "draft": body}`), as release and observations already do.

6. LOW - Malformed input gives 500 instead of 400.
   - `api.py:155`: `float(body.get("ttl_s"))` with the string abc or an empty list gives 500 internal_error (probed).
   - `api.py:196`: a non-integer Content-Length gives 500 (probed).
   - JSON NaN in a payload makes `_digest(..., allow_nan=False)` raise ValueError, which gives 500 on create (`store.py:155`). An item stored with NaN can never be released (`store.py:244`, probed).
   Fix: validate these inputs and reject non-finite numbers with 400.

7. LOW (information disclosure to non-design roles)
   - `store.py:364` and `:367`: warehouse/QC see `version`, which increments on every draft save (so draft activity leaks), and `checked_out_by` (the designer user name).
   - The observation route returns 409 for a draft-only item but 404 for a missing one (`store.py:302-307`), which is an existence oracle. Item ids are UUID4, so it is hard to exploit.
   Fix: return released-only fields to readers without read_drafts, and 404 for draft-only items on every route.

8. LOW (robustness)
   - `api.py:196-199`: `rfile.read(length)` is not checked for a short read, so a client that disconnects mid-upload leaves a truncated, self-consistent object stored.
   - The handler has no socket timeout, so a slow client holds a thread indefinitely (unbounded daemon threads), before authentication.
   - Each upload holds up to 256 MB in memory per thread. This is acknowledged in a ponytail comment and deferred to PL-0503.
   - The Server header discloses the Python version.
   - `put_object` leaks its temp file if the write fails. On Windows, `os.replace` racing a reader of the same sha can fail with PermissionError (500).

9. INFO - Checks that passed.
   - Deadlock: lock order is always `_commands` then `_lock`; no path takes `_lock` then `_commands`; `get_item` runs after `_tx` has released the non-reentrant `_lock`. No deadlock found.
   - Feed: inserted in the same transaction as each mutation; cursor and has_more are computed under one lock.
   - Non-design filtering happens after paging, but the cursor advances over hidden events, so there is no stall or gap. Probed: warehouse page shows only revision.released, cursor 2, has_more true.
   - expected_version is enforced (409). Released revisions are immutable, and editing after release creates draft N+1 (tested).
   - Checkout expiry uses a strict greater-than comparison (tested).
   - Observations require a released revision, and the role is taken from the token.
   - Object path traversal is blocked by the 64-lowercase-hex route regex and `_object_path` validation.
   - `object_visible` LIKE (`store.py:398-401`): the sha is validated hex, so percent/underscore wildcard injection is impossible. The pattern includes the surrounding quotes, so prefixes cannot match, and only the assets column is searched. Probe: a warehouse request for an asset present only in a newer draft of a released item returns 404, and the released asset returns 200. I could not defeat it. Side effect: design cannot download its own upload until a revision references it.
   - Tokens: stored as SHA-256 only, compared with `hmac.compare_digest`, and request logging is suppressed (`api.py:44-45`). The error envelope never includes a traceback or path.
   - Every route calls `_need` before acting; force checkin needs force_checkin (admin only); upload, edit and release are design/admin only.

## Test-quality notes
The tests are behavioural and not tautological; they go through real HTTP for the role, feed and idempotency paths. Missing negative tests: keep-alive desync (F1), crash-window idempotency (F2), METRIC_VERIFIED gate (F3), concurrent same-key commands, a draft-only asset on a released item, and malformed input producing 400 rather than 500.

## Required before CLAUDE_PEER_AUDITED_PASS
F1, F2, F5 and F6 fixed with tests; F3 decided and enforced or documented; branch updated to origin/main; PR CI green; TASKS.md must not tick PL-0502/0504/0506 beyond what is delivered (F4).
