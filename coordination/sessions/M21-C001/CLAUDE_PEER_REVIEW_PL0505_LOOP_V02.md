# CLAUDE_PEER_REVIEW PL-0505 sync loop (PR #98) V02

Reviewer: Claude Code (independent reviewer subagent). Builder claims were checked, not trusted.
Head: origin/feat/pl-0505-sync-loop e188e1e6 (fix commit on top of daf98a2e). Base: origin/main 8037d528.
Changed since V01: core/src/packlab_core/sync_loop.py, tests/server/test_sync_loop.py, plus a copy of the V01 review under
coordination (.../M21-C001/CLAUDE_PEER_REVIEW_PL0505_LOOP_V01.md).

## Verdict: CHANGES_REQUIRED (one small regression introduced by the Finding-2 fix; everything else holds)

## Test evidence (reviewer-run)
Temp detached worktree at e188e1e6 (.claude/worktrees/review-pl0505-loop-v02, removed afterwards; `git worktree list` shows none).
`pytest tests/server/test_sync_loop.py tests/server/test_server_sync.py` with PYTHONPATH="core/src;apps/windows-studio/src;server/src;."
-> 14 passed in 24.56s. The backoff test still takes about 10s because of Windows refused-connect retries to 127.0.0.1:9. This is cosmetic.

Reviewer probes (scratch scripts outside the repo):
- A. The V01 probe re-run (lock held elsewhere, prior status online, last_ok_at=123.0) now gives
  `SyncStatus(online=True, last_ok_at=123.0, waiting=0, failed=0, last_error='sync_busy')`. Fixed.
- B. The requested case is stop() with a short timeout while a pass is running, then start(). The pass was blocked on an Event and `stop(0.2)` returned
  False. `start()` raised `RuntimeError('sync_still_stopping')`. After the pass was released the old thread ended, and `start()` then
  restarted and `stop(2)` returned True. This behaves correctly: there are never two threads and restart works after the old thread exits.
- C. NEW regression (see R-1): stop() lands between the `while` check and `_wake.clear()`. `join(1)` -> thread still alive.
  The thread ended only after the full 5.0s interval and ran one extra pass after stop.

## V01 findings re-check
- MEDIUM-1 busy lock = outage: FIXED. sync_loop.py:86-87 maps `sync_already_running` to `online=None` (kept) and `last_error="sync_busy"`.
  sync_loop.py:98-99 do not back off for busy. last_ok_at is kept (sync_loop.py:121). Test: test_sync_loop.py:72-81.
- MEDIUM-2 lost wake: FIXED for sync_now(). `_wake.clear()` is now at the loop top (sync_loop.py:96), so a sync_now() during or after
  the pass makes the next wait return at once. Test: test_sync_loop.py:34-43 now uses interval_s=60, so only sync_now() can produce the
  result within the 10s deadline. That makes the test meaningful. But see R-1 for stop().
- MEDIUM-3 lifecycle: FIXED. stop() returns bool (sync_loop.py:65-74). start() runs under `_life_lock` and raises `sync_still_stopping`
  while a stopped thread is alive (sync_loop.py:56-60). Probe B confirms this. Clean restart is tested (test_sync_loop.py:45-47).
  The timed-out-stop -> start path has no test in the suite (only probe B). Adding one is recommended but not blocking.
- LOW-4 status race: FIXED. Read-modify-write runs under `_status_lock` (sync_loop.py:116-126). Remaining low: `on_status` is called outside
  the lock (sync_loop.py:127-129), so two concurrent publishers can deliver callbacks out of order. The Studio should read
  `loop.status` or use only the loop thread (the docstring says the UI never calls run_once). Acceptable.
- LOW-5 stale counts / local bug as outage: FIXED. waiting/failed are recounted on every publish (sync_loop.py:112-115). The generic exception keeps
  online (sync_loop.py:89-90) and does not back off while online. Tested at test_sync_loop.py:83-88. last_ok_at is kept across an outage on the
  same status (test_sync_loop.py:89-92; it seeds `offline.status = first`, which is acceptable).
- run_once never raises: still holds. `_publish` globs outside the try, but Path.glob on a missing directory returns empty.
- The docstring now states the Studio wiring contract (sync_loop.py:8-11): emit a queued signal, call sync_now() and not run_once(), and check that stop() returns True.

## New finding
### R-1 (LOW-MEDIUM, regression from the Finding-2 fix): stop() can be swallowed by the top-of-loop clear
sync_loop.py:95-102:
```
while not self._stop.is_set():
    self._wake.clear()  # before the pass ...
    status = self.run_once()
    ...
    self._wake.wait(delay)
```
Suppose stop() (sync_loop.py:68-69: `_stop.set(); _wake.set()`) runs after the thread has passed the `while` check but before `_wake.clear()`.
The clear erases stop's wake. The thread then runs one more full pass after stop() and waits the full `delay`: interval_s=15s, or
up to max_backoff_s=300s while offline. stop(10) returns False. Under the documented contract the Studio cannot release the cache folder.
start() also raises sync_still_stopping for up to 5 minutes. Probe C reproduces this deterministically: the thread was alive after join(1) and ended at 5.0s with interval 5.
V01 did not have this bug, because the clear came after the wait and the `while` check followed it.
The window is narrow but real. "Close project" happens right after a pass, which is when the loop sits at the top of the loop.
Fix (one line): re-check stop after the clear. Because stop() sets `_stop` before `_wake`, this catches every interleaving:
```
self._wake.clear()
if self._stop.is_set():
    break
```
Optionally add a test that patches `_wake.clear` the way probe C does.

## Scope
Only sync_loop.py and its test changed, plus the review-copy doc. No PackScan, Scan Master, Design Model, metric or provenance changes. No new dependencies and no secrets.
server_sync behaviour is unchanged (test_server_sync.py passes).
