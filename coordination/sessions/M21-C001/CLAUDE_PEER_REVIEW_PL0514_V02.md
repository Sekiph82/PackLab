# CLAUDE_PEER_REVIEW PL-0514 V02 (independent reviewer, not the implementer)
Scope: PR #107 branch feat/pl-0514-department-profiles, e07ec57c..e3696cda (review V01 fixes).
Method: git diff + full-file reads via git show; tests run in a detached worktree at e3696cda with PYTHONPATH=".;core/src;server/src;apps/windows-studio/src" (plain "." resolves to the main checkout via editable install), QT_QPA_PLATFORM=offscreen, -p no:cacheprovider; worktree removed.
Results: pytest tests/server tests/core/test_erp_client.py tests/core/test_erp_contract.py tests/core/test_erp_sync.py tests/studio/test_warehouse_erp.py tests/core/test_reconstruction_orchestrator.py: 186 passed. ruff: all checks passed. mypy --no-incremental core apps server tools: no issues (346 files).
V01 findings: H1, M1, M2, L1, L2, L4 fixed and exercised by non-tautological tests (real HTTPError token 400 / ERP 403 retryable:false, real BEGIN IMMEDIATE claim, ordered release_ids observed at the ERP mock). TokenRequestError subclass keeps existing ErpRequestError fields/catch sites unchanged.
Verdict: PASS_WITH_FIXES
Medium M1 (reproduced): store.outbox_mark has no status guard and outbox_requeue_failed requeues a failed revision while a later revision is pending/in flight; an operator --retry-failed concurrent with the server publisher lets a superseded revision be reset to pending/delivered/failed and reach ERP after the newer one. Fix: outbox_mark UPDATE ... AND status='pending' (cascade only if rowcount==1); requeue_failed skips entries with a later pending/delivered revision of the same item; add regression test.
Low: L1 403 without retryable flag fails per release (missing scope fails all due releases, recoverable via --retry-failed); L2 600 s lease may be shorter than many-artifact sends (idempotent, duplicate send only); L3 409 non-released-revision ordering untested; L4 from_env ValueError raised outside try/finally in __main__ after socket bind; L5 evidence runs must set worktree src paths explicitly.
Limits: ERP is the local mock only; real ERP/IdP interoperability remains an external gate.

Fixes: 3eefd955ac5d315a69ddfe01107102bfd6bd9c0b

## Addendum: fix verification (3eefd955, head 6213f630)
Reviewer: CLAUDE_PEER_REVIEW (independent, not the implementer). Worktree at 6213f630 with
PYTHONPATH=".;core/src;server/src;apps/windows-studio/src" (import path verified), removed after.
M1 fixed: outbox_mark updates only status='pending' rows and cascades superseded only on a
changed delivered row; outbox_requeue_failed skips entries with a later pending/delivered
revision (single BEGIN IMMEDIATE UPDATE). V02 repro script re-run: requeue 0 while rev 2 in
flight, rev 1 not due/claimable, stays superseded after pending/delivered/failed marks, never due.
Mutations: removing either guard fails test_v02_m1_a_superseded_revision_never_comes_back (and
the mark guard also test_outbox_delivers_once_after_erp_comes_back): tests are not tautological.
Changed test_outbox_delivers_once_after_erp_comes_back is strengthened (real lost answer via
the network: ERP stores, answer dropped, same release_id resent, one release).
L3 fixed (409 test for draft and missing revision with invalid body). L4 fixed (from_env before
socket bind, store closed, names-only parser error; test stubs PackLabServer). L2 documented.
L1 remains an accepted design choice.
Results: 189 passed (same suite); ruff all checks passed; mypy no issues (346 files).
Verdict: PASS. Limits: ERP mock only; real ERP/IdP interoperability remains an external gate.
