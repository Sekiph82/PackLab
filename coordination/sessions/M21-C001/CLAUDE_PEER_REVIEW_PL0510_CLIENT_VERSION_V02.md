# CLAUDE_PEER_REVIEW PL-0510 X-Client-Version (PR #90) V02

Reviewer: independent Claude peer reviewer (not the builder or tester). Date: 2026-12-03.
Head: feat/pl-0510-client-version @ 4e1b32684e0615f2462fcb037cbe86a171934bdf (equals origin/feat/pl-0510-client-version). Fix commit: 4e1b3268 on top of d901243f (reviewed in V01).

## VERDICT: PASS

## What the fix commit 4e1b3268 changed
- tests/core/test_erp_client.py: +1 line at line 325, `assert erp.client_versions[-2:] == [ec_client.CLIENT_VERSION, None]  # grant yes, PUT no`. It is exactly the V01 F1 proposal.
- coordination/sessions/M21-C001/CLAUDE_PEER_REVIEW_PL0510_CLIENT_VERSION_V01.md: new file. It is byte-identical (ignoring CR) to my V01 scratchpad verdict, so it was preserved without edits.
- No production code changed. The full PR diff against origin/main is now: erp_client.py +6, test_erp_client.py +7, and the V01 evidence file +36.

## F1: CLOSED
- In a temp worktree at 4e1b3268, the mandated command (`tests/core/test_erp_client.py tests/core/test_erp_sync.py tests/core/test_erp_contract.py`) passes 73 of 73, in 2 runs. test_erp_client.py alone passed 8 of 8 in 3 more runs.
- M1, always sending the header (the gate replaced with `if True`), is now killed in 4 of 4 runs. The failure is `test_the_token_never_goes_to_an_upload_host_other_than_erp`, at line 325: `['packlab/0.1.0', 'packlab/0.1.0'] != ['packlab/0.1.0', None]`.
- M2, never sending the header, is still killed (round-trip test plus line 325).
- The mutations were reverted, and the temp worktree `.claude/worktrees/review-pl0510-v02` was removed.

## Remaining
- F2 (LOW, override untested), F3 (INFO, product choice of app token) and F4 (INFO, the existing PR #85 behaviour that sends the Bearer token to explicitly trusted upload origins) are accepted as the coordinator stated. None of them blocks.
- INFO, new: `test_a_rotated_token_is_fetched_again_once` failed once, in one M1 run, and passed in all other runs. V01 also saw 1 unexplained failure in test_erp_client.py that did not repeat. This looks like an intermittent loopback-mock or timing flake that exists independently of this PR. The header gate does not touch token rotation. It is worth a separate look if it shows up in CI.

## Limits
- I did not inspect the CI/Actions run for 4e1b3268. A live ERP sync-health display was not verified.
