# CLAUDE_PEER_REVIEW PL-0510/PL-0513 device registration (PR #104), V01

Reviewer: independent Claude peer reviewer (not the builder or tester). Date: 2026-12-03.
Head: origin/feat/pl-0510-device-register cc57c2c4. Base: origin/feat/pl-0510-device-id.
Ground truth: ERP f7f40214 (read only with git show).

## Verdict: PASS (no blocking findings; 4 low, 2 info)

## Evidence
- Diff: 4 files, +98/-5 (desktop_signin.py, erp_client.py, test_desktop_signin.py, test_erp_client.py).
- Tests: a temporary detached worktree at cc57c2c4, then the 4 test files: 49 passed, 1 warning in about 26 s.
  The warning is an existing thread warning in test_desktop_signin tamper_state; this PR did not cause it. The worktree has been removed.
- Reviewer probe (scratch script against a loopback mock, run once and deleted):
  - An ERP-shaped 401 `{"error","code","detail":{"code":"step_up_required",...},"correlation_id"}` gives `ErpRequestError(401, "step_up_required")` with the correlation id, after 1 call when the token callable has no forget().
  - The body sent is `{"app":"packlab","name":<120 chars>}` with no X-Device-Id. A name with surrounding spaces is stripped and cut to 120 characters.
  - An answer id of "not-a-uuid" or a missing id gives `device_answer_invalid`. An upper-case UUID is accepted and returned in lower case.
  - A blank name gives `erp_device_name_required`.

## 1. Request/answer vs ERP: MATCH
- ERP DeviceIn: `app` pattern ^(formulab|packlab)$, `name` min 1 / max 120 (endpoints/ecosystem_identity.py:27-29). PackLab sends app "packlab" and name `strip()[:120]`, refusing an empty name (erp_client.py:272-277).
- Answer: ERP `_device_out` returns `"id": str(d.id)` with 201 (endpoints/ecosystem_identity.py:51-52, 68). PackLab reads `id`, checks it is a UUID and returns it in lower case (erp_client.py:280-283).
- Bootstrap: ERP admits a person without a device only for a POST to /api/v1/identity/devices with no X-Device-Id (services/ecosystem_identity.py:193-198). PackLab sends no X-Device-Id because the method refuses a client that has one (erp_client.py:270-271). DEVICES_PATH matches the route.
- step_up_required: ERP raises 401 with detail {"code":"step_up_required","message":...} (services/ecosystem_identity.py:258-259). The global handler wraps it as {"error","code","detail":<dict>,"path","correlation_id"} (core/exception_handlers.py:28-39). PackLab `_error` takes the code from the detail dict and the correlation id from the top level (erp_client.py:357-371). Correct.
- WWW-Authenticate: PackLab never reads response headers (`_exchange`, erp_client.py:334-348). It uses its own STEP_UP_MAX_AGE_S=300, which equals the ERP default.

## 2. acr / max_age: MATCH
- ERP accepts `acr` in IDP_MFA_ACR (default ("mfa","urn:povu:acr:mfa")) OR an `amr` containing a second factor, and requires `auth_time` within STEP_UP_MAX_AGE_SECONDS (default 300) (services/ecosystem_identity.py:240-246).
- PackLab asks for MFA_ACR="urn:povu:acr:mfa" and max_age=300 (erp_client.py:42-43; desktop_signin.py:142-145). Under OIDC, max_age makes the IdP return auth_time. An IdP that ignores acr_values (for example Entra) still passes through amr. The ERP side is configurable; PackLab hard-codes the default (see L4).

## 3. Routing: CORRECT, fails closed
- device_id set: /api/v1/logistics/load-plans/solve (logistics.view, logistics.py:973-974). Otherwise: /api/v1/sync/load-plans/solve (scope load_plan.solve, ecosystem_sync.py:73-74) (erp_client.py:262).
- A person client without a device id that reaches the sync route is refused by ERP resolve with 401 "A registered device (X-Device-Id) is required" (services/ecosystem_identity.py:200-204), before any service-scope check. It cannot get through.
- A service client wrongly given a device id goes to the staff route, and get_current_user refuses it with 403 "A service account cannot act as a person" (core/deps.py:35). This also fails closed.

## 4. Error paths: CORRECT
- 401 retry (erp_client.py:316): `hasattr(self._token, "forget")`. The person desktop_signin.TokenSource has no forget() (desktop_signin.py:198-222), so a 401 step_up_required is raised at once (probe: 1 call). With ClientCredentials, one wasted retry happens and the same error is raised. This is harmless.
- register_device on a client that already has a device id raises `erp_device_already_registered` before any network call (erp_client.py:270-271). ERP itself would allow a second registration from a registered device. Refusing it in the client is a stricter, acceptable choice (L3).

## 5. Tests: ADEQUATE for the main path, with gaps (non-blocking)
- test_erp_client.py:505-532 covers: step-up 401 then success; no X-Device-Id on registration; already_registered; person route with the device id; the service keeps the sync route.
- test_desktop_signin.py:206-220 proves acr_values, max_age and audience reach the IdP query.

## Findings
- LOW L1 tests/core/test_erp_client.py:125-133 / 505-532: the mock never asserts the request body `{app:"packlab", name}`. Only the reviewer probe checks it. The name strip, the 120-character cut, the blank-name refusal and `device_answer_invalid` are untested. Add assertions.
- LOW L2 tests/core/test_erp_client.py:512-514: the "person" registration uses ClientCredentials, which has forget(), so the 401 step-up path is exercised with a retry. The real person token (TokenSource, no forget) path is not tested. Use a plain callable or TokenSource and assert a single call.
- LOW L3 core/src/packlab_core/erp_client.py:270-271: this refuses a registration that ERP would allow (a registered device registering a new installation). Document it as intended, or drop the check if re-enrolment from a registered device is wanted.
- LOW L4 core/src/packlab_core/erp_client.py:42-43, 375-384: MFA_ACR and STEP_UP_MAX_AGE_S are hard-coded copies of ERP defaults that a deployment can change (IDP_MFA_ACR, STEP_UP_MAX_AGE_SECONDS). DEVICES_PATH, PERSON_LOAD_PLAN_PATH, MFA_ACR and STEP_UP_MAX_AGE_S are also missing from `__all__`. desktop_signin.py:144 accepts a negative max_age_s without a check.
- INFO I1 (ERP, not this PR) fmcg-erp-system backend/app/core/exception_handlers.py:28-39: the StarletteHTTPException handler builds a JSONResponse without `headers=exc.headers`. The `WWW-Authenticate: Bearer error="insufficient_user_authentication", max_age=300` header from require_step_up (services/ecosystem_identity.py:259), and the RFC 9470 header the contract promises (contract section 7a), are therefore dropped on the wire. The PackLab mock (test_erp_client.py:130) sends a header that the real ERP does not. PackLab does not depend on it. This should be raised on the ERP side.
- INFO I2: no app/UI caller of register_device or sign_in(acr_values=...) exists in this PR. Only library support and tests are delivered, and the real-IdP step-up stays an external gate.

## Not verified
- Real IdP behaviour (whether acr_values and max_age are honoured, and whether auth_time is present). The ERP side runs against a mock IdP only.
- GitHub Actions results for PR #104 were not inspected.
