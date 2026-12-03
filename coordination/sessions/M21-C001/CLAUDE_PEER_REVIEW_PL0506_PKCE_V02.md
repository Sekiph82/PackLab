# CLAUDE_PEER_REVIEW PL-0506 desktop sign-in (PKCE), PR #97, V02

Verdict: PASS (CLAUDE_PEER_AUDITED_PASS for code scope; real company IdP acceptance E3 stays EXTERNAL_PENDING)
Reviewed head: 037492056f0ca06425440bf89c3eb860f24b2543 (delta reviewed vs V01 SHA 07842183).
Changed since V01: core/src/packlab_core/desktop_signin.py, tests/core/test_desktop_signin.py, coordination/sessions/M21-C001/CLAUDE_PEER_REVIEW_PL0506_PKCE_V01.md (review evidence only).

## Evidence
- pytest tests/core/test_desktop_signin.py in temp worktree: 7 passed, 1 warning (12.58 s); worktree removed.
- ruff check on both files: All checks passed.
- V01 probe re-run against new head:
  1 idle socket then real browser -> sign-in OK (was signin_timed_out)
  2 forged state first -> receiver answers 400, keeps waiting (was abort with state_mismatch)
  3 state=%C3%A9 -> 400 (was uncaught TypeError)
  4 port closed after sign-in (unchanged)
  5 issuer "…/" matched exactly; slash/slashless mismatch in either direction -> idp_discovery_failed
  6 request after the answer -> connection refused (server closed)
  verifier length 86 (unchanged)

## R1-R4 resolution
- R1 FIXED: `_Callback.timeout = 5` (desktop_signin.py, class _Callback). BaseHTTPRequestHandler closes the timed-out connection and logs via the silenced log_message; serving loop continues. Test: test_strangers_on_the_loopback_port_cannot_block_or_crash_sign_in.
- R2 FIXED: do_GET compares state as bytes against `receiver.expected_state` with compare_digest before setting `answer`; mismatches get 400 and do not consume the slot. IdP `error` answers are still only honoured with the right state. Same test.
- R3 FIXED: `.encode("utf-8", "replace")` + bytes compare_digest; no TypeError. Same test.
- R4 FIXED: discover() validates and compares the issuer exactly as configured; well-known URL built from rstrip("/"). Test: test_an_issuer_with_a_trailing_slash_is_matched_exactly.
- N2 FIXED: "&" joiner when authorization_endpoint has a query.
- id_token: TokenSet docstring now states it is unverified and must not be trusted.

## Rename / CI guard
client_id -> app_client_id (parameter and TokenSource attribute) and positional TokenSet construction: behaviour-neutral; form field sent to the IdP is still "client_id". No secret values in the diff (dummy test tokens only). Note: `TokenSource.client_id` attribute was renamed; nothing else in the repo references it (new module).

## Residuals (non-blocking)
- Test hygiene: the 1 pytest warning is PytestUnhandledThreadExceptionWarning from the test's `_browser` helper thread receiving the expected 400 in the tamper_state case; harmless, could swallow HTTPError in the helper.
- A local attacker opening many idle connections can still delay the receiver 5 s each (bounded by timeout_s); acceptable, a local attacker has stronger options.
- In the hostile test, a non-HTTPError 200 would not hit the 400 assert, but sign-in would then fail on code=evil, so the test still fails closed.
- Still open from V01 (later tasks, not this PR): X-Device-Id header + device registration, default audience povu-erp-api at wiring, invalid_grant refresh retry storm (N3), IdpEndpoints direct construction bypasses https check (N1), RFC 9207 iss, step-up acr/amr, DPAPI persistence, real IdP acceptance (E3 EXTERNAL_PENDING).
