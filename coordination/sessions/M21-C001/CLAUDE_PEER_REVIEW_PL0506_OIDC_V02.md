# CLAUDE_PEER_REVIEW PL-0506 OIDC V02

PR #94, branch feat/pl-0506-oidc, head 893d9822fb5852cc18822f3a6177119533c5240e (fix commit on top of c6038501).
Reviewed: the diff c6038501..893d9822 (server/src/packlab_server/oidc.py, __main__.py, tests/server/test_oidc.py) and the committed
coordination/sessions/M21-C001/CLAUDE_PEER_REVIEW_PL0506_OIDC_V01.md (no secrets, keys or personal paths in it).

## VERDICT: PASS (CLAUDE_PEER_AUDITED_PASS for the code). Low residual advisories below; none of them is a bypass.

Evidence run: temp worktree .claude/worktrees/review-pl0506-v02 (removed after the run).
- `pytest tests/server`: 47 passed.
- ruff: clean.
- mypy server/src: no issues.
- I re-ran the V01 probe script and added 13 new probes (scratchpad probe_oidc.py).

## V01 findings, re-checked
- F1 FIXED (oidc.py `_principal`). The `sub` is now required first. The token's {azp, client_id} is intersected with the listed service clients:
  - The subject must equal the configured service subject, otherwise the token is refused with service_client_used_by_another_subject.
  - If the token names two different listed clients, the result is the `(None,)` path, which refuses it.
  - At start-up, a service config without a subject is refused.
  - Probes: a person with azp set to a listed client is refused; azp="" with client_id set to a listed client is refused. A listed client with the correct sub gets the service principal. This now matches the ERP rule that a person never becomes a service account.
- F2 FIXED. `JwksCache.key` writes `_fetched_at` before `_load()`, inside the lock. Concerns checked:
  - Setting the timestamp before the fetch is safe. The lock serialises the whole fetch.
  - On success the timestamp is a few seconds early, which is harmless.
  - On failure, a request with an unknown kid retries after 60 s. A known kid keeps the last good keys until the next TTL.
  - `self._keys` is only replaced after a complete `_load`.
  - Probe: 5 calls during an outage made 1 fetch, not 5. The error is AuthError (401), not 500.
  - The test also covers a refresh failure after the TTL, where the stale keys stay in use (2 fetches).
- F3 FIXED. `_time()` requires a finite number that is not a bool and has |value| < 1e11. A present nbf must be valid. Probes refuse NaN, Infinity, 1e308, a bool, and a string nbf.
- F4 FIXED. RecursionError is caught, and nested JSON now gives invalid_token.
- F5 FIXED for padding and foreign characters. A signature with "==" appended is refused.
- F6 FIXED. If two keys share a kid, neither is trusted (unknown_signing_key).
- F7 FIXED. The widest role is placed first, sorted by permission count and then by name.
- F8 MOSTLY FIXED. People are now `idp:<sub>` and service accounts are `service:<client>`. See R3 for what remains.

## Residual advisories (LOW, not blocking)
- R1. An azp or client_id given as a list or dict raises TypeError ("unhashable") when the set is built in `_principal`. api.py:83 turns this into 500 internal_error instead of 401. It needs a token signed by the IdP. Fix: keep only string values before building the set.
- R2. `_B64URL` uses `^...$` with `.match`, so one trailing "\n" passes. This cannot be reached over HTTP, because `authenticate` strips the token and header lines cannot end in a newline.
  - Non-canonical unused bits in the last base64 character are still accepted: changing the last signature character to its neighbour still verified. The token string can therefore vary while the token stays the same. This only matters for a future replay or deny-list keyed on the raw string.
  - Fix: use `fullmatch`, and re-encode the decoded bytes and compare them with the input.
- R3. TokenRegistry still accepts static users named "idp:..." or "service:..." (probe: a static user "idp:6f1c2a9e-person" was accepted). The operator controls that file, but refusing those prefixes in TokenRegistry would complete F8.
- R4. During a cold outage, the first call answers idp_keys_unavailable. Calls in the following 60 s answer unknown_signing_key, which is a misleading diagnostic only.
- R5. The fetch still runs while holding the lock (documented with a ponytail comment). A slow IdP can stall OIDC sign-in for one fetch per minute. Static-token calls are not affected. This is acceptable for a LAN server.
- R6. Duplicate JSON keys in the header or claims: the last one wins. The token is IdP-signed, so this is informational.

## Do the tests prove the fixes?
Yes:
- F1: test_a_person_cannot_pass_as_a_service_account (3 claim variants, plus the config without a subject).
- F2: test_an_idp_outage_neither_hangs_every_call_nor_drops_known_keys (fetch count, stale keys, cold outage).
- F3: test_odd_times_are_refused (6 cases).
- F4 and F5: test_malformed_and_padded_tokens_are_refused.
- F6: test_one_kid_for_two_keys_is_trusted_for_neither.
- F7 and F8: the person test asserts roles == ("design", "qc") and user == "idp:..."; the service test asserts "service:...".

Not covered: R1 to R3.

## Secrets and licensing
No secrets or private material in the fix commit. No new dependencies.

## Gates
Real-IdP acceptance (gate E3) stays open; every test uses a mock IdP. Public/factory release gates are unchanged.
