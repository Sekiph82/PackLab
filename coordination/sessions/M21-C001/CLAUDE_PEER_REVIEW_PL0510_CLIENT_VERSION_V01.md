# CLAUDE_PEER_REVIEW PL-0510 X-Client-Version (PR #90) V01

Reviewer: independent Claude peer reviewer (not the builder or tester). Date: 2026-12-03.
Head: feat/pl-0510-client-version @ d901243fbddb464e4c833df4cd38543c87b0e0c3, diffed against origin/main (merge-base diff).
Requirement: fmcg-erp-system origin/main docs/ecosystem/POVU_INTEGRATION_CONTRACT_V1.md:64 (M57.S03.T009). Clients SHOULD send `X-Client-Version: <app>/<version>` on every call. Read-only; that repo was not edited.

## VERDICT: CHANGES_REQUIRED (test-only, small)

The production code is correct. The negative path, that the header never goes to a foreign upload host, is not proven by any test. A mutant that always sends the header passes all 73 tests.

## Scope (diff)
- core/src/packlab_core/erp_client.py: +6 lines (import `__version__`, `CLIENT_VERSION`, keyword-only `client_version` argument, an origin-gated header in `_call`).
- tests/core/test_erp_client.py: +6 lines (the mock records the header, and the round-trip test asserts it).
- Nothing else changed. There are no other `ErpClient(` callers in the repo, and the new argument is keyword-only, so it is backward compatible.

## Checks
1. The header reaches every ERP call: PASS. All ERP requests go through `ErpClient._call` (the release POST, the grant POST, the upload PUT, the feed GET, the snapshot POST and GETs). The header is set per attempt, so the 401-retry path also carries it. The token request in ClientCredentials.__call__ goes to the IdP and carries no header. That is acceptable, because the IdP is not the ERP API.
2. The header never reaches a foreign upload host: the code is correct (erp_client.py:257 `_origin(url) == _origin(self.base_url)`), but this is NOT PROVEN by tests (see F1).
3. No circular import: PASS. packlab_core/__init__.py only defines `__version__` and imports nothing. `import packlab_core.erp_client` and `import packlab_core.erp_sync, packlab_core.erp_client` both work and print `packlab/0.1.0`.
4. The format matches the contract's `<app>/<version>`: PASS (`packlab/0.1.0`).
5. Tests: 73 passed, run 4 times in a temp worktree with the mandated command and PYTHONPATH. One earlier ad-hoc run reported 1 failure in test_erp_client.py that did not reproduce in 4 later runs. It may be a transient loopback-server flake; it is noted, not attributed to this PR.

## Mutation probes (my own, in the temp worktree, all reverted)
- M1 always send the header (gate replaced with `if True`): 73 passed. SURVIVES, so the foreign-host claim is untested.
- M2 never send the header: 1 failed. Killed.
- M3 change the default version: 1 failed. Killed.

## Findings
- F1 MEDIUM (test gap): tests/core/test_erp_client.py, test_the_token_never_goes_to_an_upload_host_other_than_erp (around line 309-324). That test already sends a PUT to a trusted foreign origin (localhost against 127.0.0.1) through `_authorised`, which records the header, but it asserts nothing about the header. Proposed fix, verified by me: it passes on the head and kills M1. Add after the `allowed.upload_artifact(...)` line:
  `assert erp.client_versions[-2:] == [ec_client.CLIENT_VERSION, None]  # grant yes, PUT no`
- F2 LOW: the `client_version=` override is not exercised by any test. Optionally add one assertion with a custom value.
- F3 INFO: the value is the packlab_core package version (0.1.0), not an app or server release version. It satisfies the contract shape. Whether `packlab` or `packlab-server` should be the app token is a product choice, and the override covers it.
- F4 INFO (pre-existing, unchanged): the Bearer token is still sent to trusted `upload_origins` other than the base. This PR did not change it.

## Limits
- The ERP side, meaning that sync-health actually displays the header, was not verified. No live ERP was used. CI/Actions results were not inspected.
