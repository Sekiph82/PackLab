# CLAUDE_PEER_REVIEW — PR #106 RFC 7009 revoke on Sign out (PL-0506)

Reviewer: independent packlab-security subagent (did not implement).

## Round 1 — e1dc2bbc — PASS_WITH_FIXES (no blocking security defect)
Checked OK: revocation endpoint from the issuer-matched discovery document (another host is
allowed per OIDC/RFC 8414; non-loopback http ignored); no redirects followed; no token logging;
revoke threads hold no widget; public-client form per RFC 7009; best effort.
1. Low/Medium (IdP-dependent): a new sign-in revoked the old ERP token in parallel with the new
   browser sign-in; on grant-wide IdPs (Keycloak client session, Auth0 grant) it could cancel the
   new sign-in.
2. Low: re-sign-in without Sign out never revoked the previous PackLab refresh token.
3. Low: Sign out could revoke a token a concurrent refresh had just rotated.
4. Info: tests for re-sign-in ordering missing.

## Fixes
- A new sign-in first revokes the previous ERP and PackLab sign-ins, in order, on the sign-in
  thread, and only then starts discovery/sign-in (fixes 1 and 2).
- `TokenSource.revoke()` reads and revokes under the refresh lock (fix 3).
- Test `test_a_new_sign_in_first_revokes_the_previous_ones_in_order` (fix 4).

Evidence: 20 passed (sign-in core + Warehouse/ERP Studio tests, twice); mypy clean.
Real IdP behaviour (grant-wide revocation, rotation) goes on the E3 acceptance checklist.

## Round 2 — c9d4b7e3 — PASS
All four round-1 findings fixed (ordering verified by the test against the mock IdP, revoke under
the refresh lock, no widget held by revoke threads). New Low (fails closed): a failed or
cancelled new sign-in left the old session half-alive (sync loop, Sign out enabled, revoked
token still saved). Fixed after review: a new sign-in ends the current session locally first
(`_end_session`, shared with Sign out); the ordering test also checks nothing is left behind.
Info: with an unreachable IdP the browser may open up to ~20 s later (two revoke timeouts).
