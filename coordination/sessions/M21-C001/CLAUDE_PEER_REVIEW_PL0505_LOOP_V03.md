# CLAUDE_PEER_REVIEW PL-0505 sync loop (PR #98) V03

Reviewer: Claude Code (independent reviewer subagent).
Head: origin/feat/pl-0505-sync-loop c9d9b169 (on top of e188e1e6, which was reviewed in V02).

## Verdict: PASS

## Delta since V02 (git diff e188e1e6 c9d9b169)
- core/src/packlab_core/sync_loop.py: +2 lines only. After `_wake.clear()` the loop runs `if self._stop.is_set(): break`
  (sync_loop.py:97-98). Nothing else in the module changed.
- tests/server/test_sync_loop.py: +46 lines, two new tests:
  - test_a_stop_just_before_the_wake_is_cleared_still_stops
  - test_a_timed_out_stop_blocks_start_until_the_old_pass_ends
- coordination/.../M21-C001/CLAUDE_PEER_REVIEW_PL0505_LOOP_V02.md: a copy of my V02 review (evidence only).

## Correctness of the fix
stop() sets `_stop` before `_wake` (sync_loop.py:68-69). Consider each place stop() can land:
- Before the `while` check: the check catches it.
- Between the `while` check and `clear()`: `_stop` is already set, so the new re-check catches it.
- After `clear()`: `_wake` stays set, so the next `wait` returns at once and the `while` check catches it.
So no interleaving can lose the stop. It also no longer runs an extra pass after stop. V02's R-1 is closed.
sync_now() keeps its V02 behaviour: a wake set during the pass is still not cleared before the wait.

## Test evidence (reviewer-run)
Temp detached worktree at c9d9b169 (.claude/worktrees/review-pl0505-loop-v03, removed afterwards; `git worktree list` shows none).
- `pytest tests/server/test_sync_loop.py tests/server/test_server_sync.py` with PYTHONPATH="core/src;apps/windows-studio/src;server/src;."
  -> 16 passed in 24.74s.
- Flake check: I ran the two new tests 40 times each. All 80 runs passed, at 0.33 to 0.40s per run.
- Mutation check: I put e188e1e6's sync_loop.py (without the re-check) back and ran the gap test. It FAILS (1 failed in 5.35s), so
  the test is not tautological and guards against R-1.

## Non-blocking notes
- LOW: in test_a_stop_just_before_the_wake_is_cleared_still_stops the thread is non-daemon. On a regression it waits 120s,
  because the offline status doubles the 60s interval, so pytest's exit is delayed. In my mutation run the process took several
  minutes to return. Making it `threading.Thread(target=loop._run, daemon=True)` would make a regression fail fast.
- LOW: test_a_timed_out_stop_blocks_start_until_the_old_pass_ends assumes the loop thread is already inside `slow_pass` when
  `stop(0.2)` is called. If it ever is not, the top-of-loop check exits cleanly and `stop` returns True, so the test would fail.
  It passed 40 out of 40 times. An "entered" Event set in slow_pass and awaited before stop() would make this deterministic.
- The V02 note still stands: `on_status` is called outside `_status_lock`, which is acceptable under the documented rule that the UI never calls run_once.

## Scope
Production code changed by 2 lines. No PackScan, Scan Master, Design Model, metric or provenance changes. No new dependencies and no secrets.
server_sync is unchanged.
