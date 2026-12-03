# CLAUDE_PEER_REVIEW PL-0506 OIDC V01

PR #94, branch feat/pl-0506-oidc, head c603850173b8f272ab20fe7816fc7216f7a4655a, diff origin/main...origin/feat/pl-0506-oidc.
Reference: fmcg-erp-system origin/main docs/ecosystem/POVU_INTEGRATION_CONTRACT_V1.md section 7a and
backend/app/services/ecosystem_identity.py (resolve(), verify_idp_token()).

## VERDICT: CHANGES_REQUIRED

Evidence run: temp worktree .claude/worktrees/review-pl0506 (removed after the run). Command:
`pytest tests/server` -> 37 passed. ruff check passed, mypy server/src passed (no issues). I also ran forged-token probes
(scratchpad probe_oidc.py) against OidcAuthenticator, using the test mock keys.

## What holds (PASS items)
- Alg confusion: only RS256 and ES256 are accepted (oidc.py:32, :146). The key type must match the alg (oidc.py:149). "none", HS256 with the public key as secret, and ES256 with an RSA kid are all refused, and tests cover this.
- kid injection: the kid is only used as a dict lookup (oidc.py:148, :75-82). jku/x5u/x5c/jwk header fields are never honoured, so there is no token-driven SSRF.
- ES256: a signature of any length other than 64 bytes is refused (oidc.py:156). The probe showed that a 65-byte signature and an all-zero (r=s=0) signature are both refused. High-s malleability is accepted, which is the inherent ECDSA behaviour; the token is still IdP-signed.
- RSA keys below 2048 bits are skipped (oidc.py:92). EC keys are limited to P-256 (oidc.py:95).
- Token size is capped at 16 KiB (oidc.py:134). The probe showed a 20 KB token gets invalid_token.
- aud: a missing aud, or a dict or other non-string aud, is refused with token_audience_wrong (oidc.py:171-174, probed).
- exp/iat given as bool are refused (oidc.py:176-179, _number, probed).
- iss is matched exactly (oidc.py:169).
- Fallback: a JWT-shaped string (exactly two dots) never reaches the TokenRegistry. A non-JWT never reaches the JWT path (oidc.py:127-131).
- JWKS URI comes only from operator config. It must be https, the final URL after redirects is checked (oidc.py:50-54), TLS verification uses urllib defaults, and the body is capped at 256 KiB.
- Error codes: the codes that come before the signature check (token_algorithm_not_allowed, unknown_signing_key, invalid_token) reveal nothing beyond policy. The claim-specific codes only appear for tokens with a valid IdP signature. api.py:83-84 maps unexpected errors to a generic 500 internal_error, so no tracebacks leak.
- Secrets and licensing: no secrets, keys or private material in the diff. Test keys are generated at runtime (tests/server/test_oidc.py:28-29). No new dependency: cryptography==45.0.7 is already a runtime dependency (pyproject.toml:12, Apache-2.0/BSD). No OCP/Qt/OpenMVS/model-checkpoint surface is touched.

## Findings (must fix: F1, F2, F3; the rest are recommended)

F1 (MEDIUM, privilege/identity confusion). A person token whose azp/client_id is a listed client becomes a service principal.
- oidc.py:188-190 checks `azp or client_id` against service_accounts BEFORE anything about the person.
- Probe: `_claims(azp="formulab-server")` with person roles was ACCEPTED as Principal(user='service:formulab-server', role='production').
- Probe: `azp=""` with `client_id="formulab-server"` was also accepted as the service account.
- The ERP (ecosystem_identity.py resolve()) treats a token as service only when `sa is not None and link is None`. A token linked to a person never becomes a service principal, and the ERP also requires sub (`options require sub`).
- PackLab has no link table. So if the listed client also allows interactive login, or if the operator lists the desktop client id by mistake, every person signed in through it gets the service role. That role may be design or admin. The person's own identity (sub) is dropped from audit (user='service:<client>').
- Fix: bind each service account to its expected subject, e.g. `service_accounts: {client_id: {"role", "subject"}}`, the way Keycloak service-account users have a fixed sub. Alternatively, refuse a listed-client token that also carries person indicators (the mapped role claim, preferred_username, amr/auth_time).
- Also: refuse a config where a service-account client id equals the desktop client id, and do not fall back to client_id when azp is present but empty.
- Add a test with a person token whose azp is a listed client.

F2 (MEDIUM, availability/DoS). A failed JWKS fetch has no negative caching, the fetch holds a global lock, and errors escape as 500.
- oidc.py:75-82 / :84-103: `_fetched_at` is only updated after a successful fetch. When the IdP is down or slow, EVERY OIDC request refetches: the probe saw 5 requests make 5 fetch calls. After the TTL expires, this includes requests with known kids.
- Each fetch runs under `self._lock` with `timeout_s=10` (oidc.py:47, :52). The timeout applies per socket operation, not to the whole fetch, so a trickling IdP can hold the lock longer. All OIDC authentication is serialised behind it, and an unauthenticated caller can keep triggering fetches.
- fetch_jwks raises OSError/URLError/json ValueError, not AuthError. These surface as 500 internal_error (api.py:83-84), not 401/503.
- Fix: record the attempt time on failure (backoff), keep serving the last good keys when a refresh fails, wrap fetch errors as AuthError("jwks_unavailable") or a 503, and bound the total fetch time.
- Add tests for an IdP outage and for a refresh failure with stale keys.

F3 (LOW-MEDIUM, claim validation). NaN/Infinity times are accepted, and an nbf of the wrong type is ignored.
- json.loads accepts the NaN/Infinity literals. `_number()` (oidc.py:206-207) does not reject them, and comparisons against NaN are always False.
- Probes ACCEPTED: exp=NaN, exp=Infinity, exp=1e308, iat=NaN. nbf="9999999999" (a string) is silently ignored (oidc.py:182-183).
- This needs an IdP-signed token, but it is the defence-in-depth check the PR claims ("an expired token is never honoured", oidc.py:9).
- Fix: require math.isfinite for exp, iat and nbf, reject a present nbf that is not a number, and consider a maximum lifetime (exp - iat). Use `json.loads(..., parse_constant=<raise>)`.
- Add tests.

F4 (LOW). Deeply nested JSON before the signature check gives a 500.
- A header of `"[" * 12000` (base64url, under 16 KiB) raises RecursionError, which oidc.py:141 does not catch. It is mapped to a 500 by api.py:83.
- This can be triggered without authentication. It does not crash the server, but it should be a 401.
- Fix: catch RecursionError, or cap the header segment (for example 2 KiB) before json.loads.

F5 (LOW). Base64 decoding is non-strict.
- `_b64` (oidc.py:39-40) uses base64.urlsafe_b64decode without validation. A token with "==" appended to the signature was ACCEPTED, so the same token can be written as more than one string.
- This cannot be exploited today, but it matters for any future replay or deny-list keyed on the token string.
- Fix: reject "=" and characters outside the base64url alphabet.

F6 (LOW). Duplicate kid across key types: the last key wins silently.
- In `_load` (oidc.py:94/99), an RSA key and an EC key with the same kid overwrite each other. The probe showed a valid RS256 token being refused with token_algorithm_not_allowed.
- There is no confusion risk, because the kind check at oidc.py:149 holds, but it causes an availability problem during rotation. Key by (kid, kty) or keep a list.
- Duplicate JSON keys in the header or claims: the last one wins (probed with alg none then RS256). The token is still IdP-signed, so this is informational.

F7 (LOW). The audit role of a multi-role person is the alphabetically first role.
- oidc.py:203 sets `role=roles[0]`. api.py records `who.role` on observations (`store.add_observation(who.user, who.role, ...)`) and in 403 details.
- A design+qc person's QC observation is stamped "design". Record the roles that grant the permission, or all roles.

F8 (LOW). Principal.user namespace collision.
- OIDC `sub`, the static-registry `user` and `service:<client>` share one namespace. store.checkout/checkin and store.idempotent key on who.user (api.py _command).
- A static user named "service:formulab-server", or equal to an IdP sub, would share checkout ownership and the idempotency-replay cache with the other principal.
- Fix: prefix OIDC users (for example `oidc:<sub>`, or iss|sub), or refuse registry users that collide.

F9 (INFO).
- There is no `typ` check (at+jwt) and azp is not checked against the expected desktop client. Mitigated by aud=packlab-server.
- Leeway is 60 s; the ERP uses 30 s (IDP_LEEWAY_SECONDS). This is acceptable but should be made consistent or documented.
- Static registry tokens that contain exactly two dots can no longer be used when --oidc is on (probe: "a.b.c" in the registry was refused). Document this.
- Fetching the redirect target before the https check (oidc.py:53) sends a credential-free GET. Acceptable.

## Tests (question 7)
tests/server/test_oidc.py covers: alg none/HS256/kind mismatch, unknown kid, iss, aud string-mismatch, expired, iat/nbf future, missing exp, missing sub, no role, tampered payload, rotation, the fallback, the config role check, and the HTTP 401 path.

They do NOT prove:
- person-versus-service separation (F1)
- IdP outage or lock behaviour (F2)
- NaN/Infinity/bool/wrong-type times (F3)
- the nesting DoS (F4)
- canonical base64 (F5)
- duplicate kid (F6)
- ES256 wrong-length signature
- an oversize token
- a non-string aud
- a JWT-shaped string never reaching the registry

The ES256 happy path is covered.

## Gates
Real-IdP acceptance (E3) remains open; every test here uses a mock IdP with generated keys. This review does not change any public/factory release gate.
