# CLAUDE_PEER_REVIEW PL-0506 hardening V01 (PR #114)
Reviewer: independent Claude subagent (did not author). Date: 2026-12-04.
Source: feat/pl-0506-signin-hardening head 5892e5768f931f815c7136c7b231e6f894cf81a6, base 89ccec8a.
Verdict: PASS_WITH_FIXES

Evidence: pytest (test_desktop_signin, test_secure_store, test_warehouse_view, test_warehouse_erp, server/test_oidc): 62 passed, 1 warning (existing tamper_state fake-browser thread HTTPError 400). mypy clean (352 files). ruff check core apps server tools tests clean. Mutations (11): 9 killed; SURVIVED M4 (error handled before iss) and M7 (keep() deletes before session check).

Findings:
- F1 Medium (test gap): iss-before-error ordering (desktop_signin.py:172-178) correct but untested.
- F2 Medium (test gap): old-session on_refresh(None) must not delete a newer sign-in (warehouse_view.py:275-284); code correct, untested.
- F3 Low/Info: resume failure delete (warehouse_view.py:227-228) not under _session_lock/session snapshot; mitigated by disabled Sign in during resume.
- F4 Info: HTTP 200 + error=invalid_grant without access_token treated as INVALID_GRANT (fail-closed).

Security conclusions: RFC 9207 exact match vs discovered issuer, missing iss refused when advertised, empty iss refused; no refused/forged path yields tokens; invalid_grant stops refresh without IdP contact and deletes the DPAPI file only for the current session; transient failures keep the DPAPI-only token without retry storm; audience url-encoded, non-secret, interactive-only; no tokens logged or stored in plain text; no new dependencies/secrets.
Limits: no real IdP run; F1/F2 tests required before [x].

## Fix verification (V01-R1)
Reviewer: independent Claude subagent (did not author). Date: 2026-12-04.
Source: PR #114 head f3fbb034a787e9cbc2d0dec40191c829146ca714 (fix commit ab056529 on top of 5892e576).
Verdict: PASS

- F1 fixed: test_rfc9207_the_authorization_answer_must_come_from_this_issuer gains deny=True cases (wrong iss; advertised support + missing iss) expecting idp_issuer_mismatch and no token POST. Mutation M4 (error handled before iss) now KILLED.
- F2 fixed: test_an_old_sign_ins_refusal_never_deletes_a_newer_saved_sign_in - an old session's on_refresh(None) after _end_session + new sign-in leaves the newer DPAPI sign-in. Mutation M7 (keep() deletes before session check) now KILLED.
- F3 fixed: resume_sign_in snapshots _session under _session_lock before starting the thread (warehouse_view.py:216-217) and deletes on INVALID_GRANT only under the lock while still current, ReferenceError-safe (230-235). Lock scope holds only an attribute read + unlink; no Qt call or IdP request under the lock; no nested acquisition; no deadlock found. Mutations M12 (no current==session check) and M13 (snapshot taken at failure time) KILLED by the same test (blocked refresh, newer sign-in saved meanwhile, rt-c survives).
- Validation: pytest (test_desktop_signin, test_secure_store, test_warehouse_view, test_warehouse_erp, server/test_oidc) 65 passed, 1 warning (existing tamper_state fake-browser HTTP 400); ruff check core apps server tools tests clean; ruff format --check on committed blobs clean; mypy --no-incremental core apps server tools clean (352 files).
- Limits: F3 race test uses monkeypatched discover/refresh (real-IdP invalid_grant path covered by V01 tests); no live Keycloak/Auth0 run.
