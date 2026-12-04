# CLAUDE_PEER_REVIEW ERP client flaky test V01 (PR #134)

- Reviewer: independent Claude Code reviewer subagent (did not author the change; raised the
  issue as F6 in CLAUDE_PEER_REVIEW_PL0520_0521_V01).
- PR: #134, branch `fix/erp-client-test-flaky`, head `7ba27afe`, base `85523030`.

## Verdict: PASS

## Scope check
- `git diff 85523030 7ba27afe`: one file, `tests/core/test_erp_client.py`, +5/-2, inside the
  mock's `_Handler.do_POST`. No product code, contract, workflow or TASKS.md change.
- `do_POST` now reads the body (by Content-Length, existing `_body()`) once, before the
  `/token` 401 and before `_authorised()` can answer 401; the token form and the JSON document
  are parsed from that one read. No later `_body()` call remains in `do_POST` (it would now
  read nothing). `do_PUT` already read its body before any reply; `do_GET` has no body.

## Root cause, not a mask
- The failure was `ErpRequestError: erp_0_unreachable: ConnectionAbortedError` on the second
  import after the token is cleared: the mock answered 401 with the JSON request body still
  unread, and closing a Windows socket with unread data sends RST, so the client sometimes saw
  an aborted connection instead of the 401. Reading the body first removes exactly that.
- The test still exercises the client path it is meant to: tokens are still cleared, the
  first POST still gets 401, the client still forgets the token, fetches a second one and
  retries once (`tokens_issued == 2` still asserted). The client code is unchanged.
- The client's behaviour on a real mid-request reset (retryable `unreachable`) is correct and
  is not hidden. An ASGI server in front of the real ERP normally receives the whole request
  before answering (not verified against the ERP here), so the mock is not more lenient than it.

## Evidence (reviewer's own runs, Windows, repo venv)
- Single-process stress loop (own script: fresh MockErp per iteration, the test function
  called directly, 200 iterations):
  - head 7ba27afe mock: 0/200 failures, second round 0/200;
  - base 85523030 mock (only the test file swapped back, then restored; `git diff` clean):
    7/200 failures, all `ConnectionAbortedError`. This matches the builder's 7/200 -> 0/200.
- `pytest tests/core/test_erp_client.py tests/core/test_erp_qc_evidence.py`: 47 passed.
- `ruff check` and `ruff format --check` on the changed file: pass.
- GitHub Actions for 7ba27afe (`gh pr checks 134`): Locked Python quality success (run
  47304510925); Scan tracked repository for signing material pass (run 47304510801).

## Limits
- A loop of 400 passing runs bounds, but does not prove, the absence of other rare races in
  the mock (threaded server, real loopback sockets).
