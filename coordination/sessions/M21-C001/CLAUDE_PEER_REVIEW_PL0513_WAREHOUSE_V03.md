# CLAUDE_PEER_REVIEW PL-0513 Warehouse page V03

Reviewer: Claude (independent source reviewer; did not author the PR). PR #99, head 510991f1681f8c9c2850a084dc64de3c81894a01 (V02 was at 2a7ce753).

## Verdict: PASS

## Diff 2a7ce753..510991f1 (confirmed that nothing else changed)
Only these files changed:
- apps/windows-studio/src/packlab_studio/warehouse_view.py (+11/-3)
- tests/studio/test_warehouse_view.py (+32)
- the V02 review record coordination/sessions/M21-C001/CLAUDE_PEER_REVIEW_PL0513_WAREHOUSE_V02.md

shell.py, i18n.py, navigation.py and the server/core code are untouched.
- warehouse_view.py:181-183: the loop's on_status emits `(sender, status)` through a lambda with the loop bound as a default argument. This is still only a queued signal emit from the sync thread.
- warehouse_view.py:219-220: reload() clears the selection and calls setCurrentCell(-1, -1) before it rebuilds the rows. It re-selects only the same id.
- warehouse_view.py:260-266: _show_status drops updates whose sender is not self.loop. The auth set adds unknown_signing_key and service_client_used_by_another_subject.

## Evidence (reviewer, temp worktree .claude/worktrees/review-pl0513-v03 at 510991f1, removed afterwards; probes deleted, nothing committed)
- Requested suite (test_warehouse_view, test_studio_visual_polish, test_navigation, test_shell, test_project_menus, tests/server): 101 passed in 44 s, offscreen.
- P4 re-run (fake agent):
  - B selected, then B disappears: the selection is None (V02: it silently moved to A). LOW-1 FIXED.
  - Re-order check: B selected at row 1, list re-ordered to [B, A]: B is still selected, at row 0. A second reload keeps B. The MEDIUM-2 fix still holds.
  - My first P4 attempt failed because of a bug in my probe (it selected row 1 in a table that had one row). The corrected probe passes.
- LOW-2 probe (real local server):
  - Loop A started with "expired-token" as alice. I waited until A had published invalid_token, before the GUI processed it.
  - I then connected as wally with wh-token and processed events.
  - The new loop is kept (`view.loop is new`) and the status shows "Online.". A's stale auth error no longer stops B. LOW-2 FIXED.
- New test test_a_vanished_selection_is_cleared_and_stale_loops_are_ignored covers both. Its stale-loop part uses a fake sender `object()`, a unit-level check; my probe above covers the real two-loop race.

## Remaining
- NOTE carried from V02 (NOT_VERIFIED, real IdP): with an opaque access token the cache key falls back to a hash of the token. Each sign-in then gets a new folder, so offline-queued observations stay in the previous folder. Prefer the id_token `sub`. This goes with the open PL-0506 audience item.
- The real PKCE path from start_sign_in into sync is still untested.
- PL-0513 stays [ ]: load-planning UI, constraint views, real IdP/ERP (MOCK only).
