# CLAUDE_PEER_REVIEW PL-0506 DPAPI secure store, PR #102, V03

Reviewer: independent Claude security/code reviewer (not the implementer)
Source: origin/feat/pl-0506-secure-store @ 8ab5c8de4e1b7384539f7bfb4f714de6b9628c86
Delta reviewed: acf48fb5..8ab5c8de (warehouse_view.py and tests/studio/test_warehouse_view.py)
Verdict: PASS (CLAUDE_PEER_AUDITED_PASS for the code). Real IdP acceptance (E3) remains EXTERNAL_PENDING_REVIEW.

## Evidence
- Temp worktree .claude/worktrees/review-pl0506-tmp3 (detached at 8ab5c8de), removed afterwards.
- pytest tests/core/test_secure_store.py tests/core/test_desktop_signin.py tests/studio/test_warehouse_view.py:
  16 passed, 1 warning. The warning is the same unrelated thread warning seen in V01 and V02.
- The new test test_sign_out_during_a_save_still_ends_signed_out passed in 5 of 5 separate runs.
- probe_signout.py: after sign_out None, after late refresh False (V01 M-1 stays fixed).
- probe_toctou_v03.py is the V02 probe adapted so that sign_out runs on another thread, as the GUI thread would.
  - It holds keep() for 0.5 s after the session check, inside the DPAPI call.
  - It prints: threads finished True, sign_out waited 0.50s, after sign_out during save False,
    late refresh after sign_out saved False.
  - N-1 is CLOSED.
- The old V02 probe_toctou.py now hangs (stopped by timeout 15, exit 124). This is expected and is not a product
  deadlock: that probe calls view.sign_out() on the same thread from inside secure_store._protect while keep()
  holds the non-reentrant lock. In product code secure_store has no reference to the view; it imports only ctypes,
  json, os, sys, tempfile, pathlib and typing.
- ruff check passes. ruff format --check with line-ending=auto reports the files as already formatted.

## N-1 closure (warehouse_view.py)
- Line 140: `_session_lock = threading.Lock()`.
- Lines 201-203: sign_out bumps `_session` and deletes signin.dpapi under the lock. Line 204: close_sync runs
  after the lock is released.
- Lines 213-216: `_new_session` increments and returns under the lock, so no increment from a worker thread can
  be lost.
- Lines 223-240: keep() returns early when there is no refresh token. It then does the session compare and
  secure_store.save under the lock as one step.
- Line 242: the first `keep(tokens)` runs after `_new_session()` has released the lock, so the lock is never
  acquired twice on the same thread.
- Result: a save already holding the lock finishes, then sign_out deletes the file. A save that starts after
  sign_out sees a stale session and does nothing. Both orders end signed out.

## Deadlock analysis
- Lock order: keep() runs inside TokenSource._lock (desktop_signin.py, `__call__` calls on_refresh) and then
  takes _session_lock. So the order is TokenSource._lock -> _session_lock.
- Nothing takes them the other way round:
  - sign_out and _new_session hold _session_lock only around an int bump and file delete.
  - sign_out does not call token().
  - close_sync (which starts the stop thread) runs outside the lock.
- secure_store.save/delete never call back into the view or Qt.
- No cycle, so no deadlock.
- Cost: the GUI thread can wait for one DPAPI save plus fsync while it holds sign_out. That is milliseconds, and
  acceptable.

## INFO (not blocking)
- The new test calls view.sign_out() on a non-GUI thread. That touches widgets off the GUI thread. It works with
  the offscreen platform and is not product code; a later refactor could split a lock-only `_forget()` helper.
- The test's ordering does not strictly prove that sign_out reached the lock before release.set(). Both
  interleavings must end signed out, and it passes either way. probe_toctou_v03 forces the interesting
  interleaving.
- V02 notes still open: sign_out does not revoke the token at the IdP (RFC 7009), and a sign-in already in progress
  that completes after Sign out reconnects. Both are follow-ups.

## Secrets, licensing, public repo
- The delta contains no secrets, no new dependencies and no license impact. Test tokens are dummies.
