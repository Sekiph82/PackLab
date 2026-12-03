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
