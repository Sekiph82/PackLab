# CLAUDE_PEER_REVIEW PL-0506 desktop sign-in (PKCE), PR #97, V01

Verdict: CHANGES_REQUIRED (security core is sound; three small receiver/discovery fixes needed before [x])
Reviewed SHA: 07842183414beec58cfcf10949b65759968d2cb2 (origin/feat/pl-0506-desktop-signin), diff vs origin/main: 2 files, +425.
Contract: fmcg-erp-system origin/main docs/ecosystem/POVU_INTEGRATION_CONTRACT_V1.md section 7a (read-only).
Tests: `pytest tests/core/test_desktop_signin.py` in temp worktree -> 5 passed in 3.35s (worktree removed).
Adversarial probes (scratch script, not committed) confirmed R1-R3 below.

## Passes
- PKCE (RFC 7636): verifier = token_urlsafe(64) -> 86 chars / 512 bits, unreserved charset (desktop_signin.py:40); S256 challenge, no padding (:41-42); method S256 sent (:125). `[:96]` slice is a no-op (harmless).
- state: 256-bit token_urlsafe(32) (:115), checked before `error`/`code` are trusted (:140-146), so an attacker cannot inject an IdP error or a code without the state.
- Loopback (RFC 8252 7.3/8.3): binds 127.0.0.1 port 0 (:116), redirect_uri uses literal 127.0.0.1 not localhost (:117); same redirect_uri sent at exchange (:152).
- One answer only: second /callback gets 404 (:90); non-/callback paths 404; access log suppressed (:85-86).
- Port closed after sign-in: server_close in finally (:136); probe confirmed connect refused afterwards.
- Token exchange: no-redirect opener (:243 via erp_client.py:63-68); 3xx -> status!=200 -> token_refused; no client secret; no tokens/codes logged; IdP error text truncated to 60 chars (:228). https enforced for discovered endpoints (:56,63-66, erp_client.py:77-83).
- Refresh: keeps old refresh token if IdP omits one, uses rotated one otherwise (:177-178); TokenSource locks around check+refresh (:202-205) so no double refresh; failure leaves old tokens and raises SignInError.
- Mix-up (RFC 9207): single configured IdP, discovery issuer is checked; mix-up needs multiple ASes -> not exploitable now.

## Required changes
R1 (Medium, availability/robustness) Receiver blocks forever on an idle connection. `_Callback` has no `timeout` (BaseHTTPRequestHandler default None), and `_serve_until_answer` (:208-212) is single-threaded, so a connection that never sends a request line (any local process, or a browser speculative preconnect) blocks `handle_request`; the real callback is never read. Probe: idle socket opened first, then real browser -> `signin_timed_out` after 4.0 s although the IdP redirected correctly; serving thread stays blocked (daemon leak). Fix: `timeout = 5` class attribute on `_Callback` (one line). Add a test.
R2 (Medium, local DoS / race) First /callback wins even with a wrong state (:90,94). Any local process or web page port-scanning 127.0.0.1 can send `/callback?state=x` first and abort the sign-in. Probe: forged hit then genuine redirect -> `signin_state_mismatch`. Not a token compromise (state blocks injection), but trivial to abort. Fix: in do_GET, only accept (set `answer`) when `compare_digest(state)` matches; otherwise 400 and keep waiting (store expected state on the receiver). Add a test.
R3 (Low, crash) `secrets.compare_digest` on str raises TypeError for non-ASCII (:140). Probe: `/callback?state=%C3%A9` -> uncaught `TypeError`, not SignInError. Fix: compare `.encode()` bytes. Resolved together with R2.
R4 (Medium, interoperability) Issuer comparison strips the trailing slash before comparing (:56,59). OIDC Discovery 4.3 requires the returned issuer to be identical to the configured issuer. Auth0 issuers end with "/" (the codebase explicitly targets Auth0/Okta, erp_client.py:87), so `discover("https://t.auth0.com/")` always fails with `idp_discovery_failed`. Fix: build the URL from `issuer.rstrip("/")` but compare `document["issuer"] == issuer` as configured; return that issuer. Add a trailing-slash test.

## Recommended (non-blocking)
N1 `IdpEndpoints` can be constructed directly with http endpoints, bypassing `_safe_url`; re-check token_endpoint in `_token_request` or in `__post_init__`.
N2 authorization_endpoint with an existing query (e.g. Azure B2C `?p=`) gets a second "?" (:129); use "&" when a query exists.
N3 Refresh failure with `invalid_grant` is retried on every `token()` call (hammers IdP); clear refresh_token / map to `signin_required`.
N4 Wall clock (`time.time`) for expiry; a clock jump can cause a late refresh -> ERP 401. Acceptable with 60 s margin; handle 401-then-refresh in the client wiring later.
N5 `expires_in` as string (some IdPs) silently becomes 300 s; acceptable conservative default.

## Contract 7a gaps (classification)
- X-Device-Id header + device registration (POST /api/v1/identity/devices): NOT in this PR, not in erp_client.py (grep: no "device"). Needed when TokenSource is wired into ERP person calls -> LATER (track as follow-up task; PR must not be described as ERP-call-ready).
- Audience `povu-erp-api`: `audience` defaults None (:108). Required for Auth0-style IdPs; caller must pass ERP_AUDIENCE -> LATER (wiring), recommend default to ERP_AUDIENCE or document.
- nonce / id_token validation: id_token stored unvalidated (:75,232). Safe ONLY while PackLab never trusts id_token claims (ERP validates access tokens server-side). LATER; add a docstring warning "id_token is unverified, do not use for identity".
- iss authorization response parameter (RFC 9207): LATER (only needed with multiple IdPs).
- Step-up (acr/amr, auth_time) for approvals: LATER (approval flows).
- Persistent refresh token (DPAPI): declared later in module docstring (:9).
- Real IdP acceptance (E3): EXTERNAL_PENDING.

## Test adequacy
Tests prove: S256 correctness, full code+PKCE round-trip with verifier checked by mock (test:84-93), refresh-token retention, refresh-margin behaviour, state mismatch, IdP denial, https enforcement, issuer mismatch, timeout, signin_required.
Not proven: second/late answer 404, idle-connection resilience (R1), forged-state race (R2), non-ASCII state (R3), trailing-slash issuer (R4), redirect refusal on token endpoint, refresh failure path, concurrent TokenSource callers, port closure after sign-in. Add tests for R1-R4 at minimum.

## Secrets / licensing
No secrets, keys, tokens, private data or new dependencies in the diff (stdlib only). Test tokens are dummy literals ("at-1", "rt-1"). No license concerns.
