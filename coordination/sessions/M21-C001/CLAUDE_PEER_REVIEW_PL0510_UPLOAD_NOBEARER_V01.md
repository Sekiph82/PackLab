# CLAUDE_PEER_REVIEW PL-0510 upload PUT without bearer, V01

Reviewer: Claude Code (independent reviewer subagent; did not author the change)
Date: 2026-12-03
Branch: origin/fix/erp-upload-no-bearer @ 7d147abb1aa8dc71f9149d16498680c8d46062b1
Base: origin/main @ 1be3aa6374ebac5fe20099471bd9b5a4cd274178
Diff: 2 files, +15/-7 (core/src/packlab_core/erp_client.py, tests/core/test_erp_client.py). Nothing else changed.

## Verdict: PASS (with 2 LOW non-blocking test-strength notes)

## ERP authority (read-only, fmcg-erp-system)
Commit 5c2f23ca is on ERP origin/main. backend/app/api/v1/endpoints/ecosystem_imports.py moves
`PUT /artifacts/upload/{artifact_id}` from `router` with `require_service_scope("artifacts.write")`
to the `public` router; the HMAC check (`art.check_signature("upload", ...)`), size/digest/type and single-use
(409) checks stay. module_registry.py adds the route to PUBLIC_ROUTES. The upload-request (grant) still needs
artifacts.write. The ERP test now PUTs with no bearer (200, 403 bad sig, 422, 409, 415). PackLab's change matches.

## Checks
1. PUT sends no token: erp_client.py:206 `self._call("PUT", url, (data, media_type), bearer=False)`;
   erp_client.py:266-268 builds headers with Accept only and adds Authorization only when `bearer`.
   Unconditional for every upload origin (ERP base and extra upload_origins). Verified by test
   tests/core/test_erp_client.py:368 (foreign trusted origin) and by my own throwaway probe on the same-origin
   PUT (`erp.put_authorizations == [None]`, passed; probe not committed).
2. Other calls still send it: default `bearer: bool = True` (erp_client.py:261); every other caller
   (182, 219, 226, 239, 249, 253) uses the default. The mock still enforces `_authorised` on POST/GET.
   Mutation default->False: 8 of 9 test_erp_client tests fail, so this is covered.
3. 401 refresh: erp_client.py:279 `if bearer and status == 401 ...` keeps forget-and-retry for bearer calls;
   test_a_rotated_token_is_fetched_again_once (test file :324) passes; my probe also confirmed refresh on
   feed_page (tokens_issued == 2). For the PUT a 401 now raises immediately, which is right: a new token cannot
   repair a signed link.
4. Lost answer / 409: logic at erp_client.py:194-211 unchanged. A PUT 409 raises from _call without touching
   the token, then the loop re-grants (with bearer) and gets already_stored. test_a_lost_put_answer_is_recovered
   (:333) passes; the mock's single-use 409 is still before the digest check (:249-252).
5. X-Client-Version still goes on same-origin calls, PUT included (erp_client.py:271); no change.

## Tests run (temp worktree .claude/worktrees/review-pl0510-nobearer at 7d147abb, removed afterwards)
PYTHONPATH="core/src;apps/windows-studio/src;server/src;." .venv python -m pytest
tests/core/test_erp_client.py tests/core/test_erp_sync.py tests/core/test_load_plan.py -> 38 passed in 9.22s.

Mutations (reverted, test_erp_client.py only):
- M1 PUT bearer=True -> 1 failed (token_never_goes... test). Killed.
- M3 default bearer=False -> 8 failed. Killed.
- M2 drop `bearer and` from the 401 guard -> 9 passed. Survives (benign: it would only repeat a PUT once).
- M4 `bearer=` True for same-origin PUT only -> 9 passed. Survives.
- M5 no 409 re-grant on PUT -> 9 passed. Survives (pre-existing gap, not introduced here).

## Findings
- LOW-1 tests/core/test_erp_client.py:304-322 / :368: the no-bearer assertion is only made for an upload on a
  second trusted origin. A regression that sends the bearer to a same-origin signed URL (M4) is not caught,
  and the round-trip test no longer sees the PUT in `client_versions` since the mock PUT dropped `_authorised`.
  Suggest adding `assert erp.put_authorizations == [None]` in test_upload_then_release_round_trip_on_the_mock.
- LOW-2 erp_client.py:208-211: the PUT-409 re-grant branch has no test (pre-existing; M5 survives). The mock
  could return 409 on a PUT whose bytes were stored by a parallel upload. Not caused by this PR.
- INFO deployment coupling: against an ERP build without 5c2f23ca the PUT will now get 401 and fail without
  retry. ERP main has 5c2f23ca, so this is a release-ordering note only.

No security regression: the token now reaches strictly fewer URLs; trusted-origin and redirect refusal are unchanged.
