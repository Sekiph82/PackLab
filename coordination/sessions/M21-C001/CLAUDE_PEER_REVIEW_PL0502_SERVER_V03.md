# CLAUDE_PEER_REVIEW - PL-0502 PackLab Server first slice - V03

Reviewer: independent Claude peer reviewer. I did not author the code or TASKS.md.
Date: 2026-11-30. Scope: `feat/pl-0502-packlab-server` HEAD `56d4dfca` (fix for V02 R1/R2), compared with `bf28370c`. Worktree: `.claude/worktrees/pl0502-review` (clean before this file).

## Verdict: PASS_WITH_FINDINGS

R1 and R2 are fixed and verified by my own probes. The remaining findings are LOW or INFO and do not block. Acceptance as CLAUDE_PEER_AUDITED_PASS for this server slice also needs PR #74 "Locked Python quality" green at the final HEAD (PENDING when I checked). PL-0502, PL-0504 and PL-0506 must stay unchecked in TASKS.md until their remaining scope exists (container deployment, HTTPS evidence, per-user drafts, OIDC). This verdict covers the first slice only.

## Evidence I gathered myself
- `pytest -q tests/server tests/ci/test_windows_python_quality_workflow.py`: 19 passed.
- `ruff check`: clean. `ruff format --check` with auto line endings: 7 files already formatted. `mypy server`: no issues.
- PR #74 CI: signing scan passed; Locked Python quality PENDING (NOT_VERIFIED).
- Raw-socket probes against a live server at this HEAD (scratch scripts outside the repo). Every case below produced exactly one response, a `Connection: close` header, and a closed socket:
  - GET with a body on /health (no token), /v1/items and /v1/objects/{sha}: 400.
  - GET with Transfer-Encoding chunked, and Transfer-Encoding plus Content-Length 0: 400.
  - Pipelined GET items and pipelined object download: 200, second request not served.
  - Successful POST /v1/objects followed by trailing request bytes: 201, trailing bytes ignored.
  - POST 401 with a smuggled body: 401.
  - DELETE, PATCH and HEAD: 501 from the stdlib `send_error`, with close.
  - Duplicate Content-Length (1 and 50): 201 using the first value, then close.
  - GET with Content-Length 00: 400 (conservative). Content-Length 0: 200. HTTP/1.0: 200.
- V02 regression probes re-run, all unchanged PASS:
  - 401/403 desync, a bad Content-Length and chunked POST all get one response each.
  - METRIC_VERIFIED: 409.
  - Draft-only asset: 404 to warehouse. Released asset: 200.
  - Warehouse sees version, checked_out_by and head as null.
  - ttl_s as a string, list or bool: 400. NaN: 400.
  - Observing a draft-only item: 404.
  - 8 concurrent same-key creates: 1 item.
  - Mixed stress (16 threads x 64 create/checkout/draft/feed/release sequences): only 200/201, no hang.
  - A failing command or ZeroDivisionError inside `idempotent` rolls back the item and the feed event; the key can be reused; depth returns to 0 and the lock is released.
- R2 probe: I wrapped the connection so the first COMMIT raises `OperationalError`. The error propagated, `in_transaction` was False, `_depth` was 0, and the next write succeeded. Only the second item and its single feed event exist.

## Findings
1. LOW - R2 has no regression test. The repo tests do not exercise COMMIT failure. My probe above shows the code is correct, but a small test (fake connection whose COMMIT raises once) would lock it in.
2. LOW - Unsupported methods (DELETE, PATCH, HEAD, OPTIONS) are answered by the stdlib `send_error` with an HTML body, not the JSON error envelope. They do close the connection, and nothing sensitive leaks. Fix later, for example with a `do_*` fallback that sends `{"error": {"code": "method_not_allowed"}}` as 405.
3. INFO - Duplicate or conflicting Content-Length headers are not rejected; the first one is used. Because every connection now closes after one response, this cannot desync the server side. Rejecting them (400) would be stricter defence in depth behind a proxy.
4. INFO - One request per connection (a `ponytail:` comment documents it) costs a TCP setup per call between the proxy and the server. That is acceptable for a department LAN service; revisit if the PL-0505 sync agent shows measurable latency.
5. INFO - Carried over, and correctly deferred or out of scope for this slice:
   - 256 MB uploads held in memory (PL-0503);
   - container deployment and HTTPS evidence (PL-0502 remainder);
   - per-user drafts (PL-0504);
   - OIDC (PL-0506);
   - METRIC_VERIFIED evidence fields (PL-0510).
   Client disconnects print a traceback to stderr through `handle_error`; it contains no tokens or bodies.

## Conditions recorded for the coordinator
- Server slice (head `56d4dfca`): PASS_WITH_FINDINGS, conditional on green PR CI at the final HEAD.
- Do not tick PL-0502, PL-0504 or PL-0506 on this slice alone.
