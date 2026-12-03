# CLAUDE_PEER_REVIEW PL-0505 sync loop (PR #98) V01

Reviewer: Claude Code (independent reviewer subagent). Builder/tester claims were not relied on.
Base: origin/main 8037d528. Head: origin/feat/pl-0505-sync-loop daf98a2e (single commit).
Diff: core/src/packlab_core/sync_loop.py (+99), tests/server/test_sync_loop.py (+68).

## Verdict: CHANGES_REQUIRED

## Test evidence (reviewer-run)
Temp detached worktree at daf98a2e under .claude/worktrees/review-pl0505-loop (removed afterwards; `git worktree list` confirms).
`python -m pytest tests/server/test_sync_loop.py tests/server/test_server_sync.py` with
PYTHONPATH="core/src;apps/windows-studio/src;server/src;." -> 13 passed in 22.15s.
Slowest: backoff test 10.20s, offline/online test 4.11s. On Windows, each connect to 127.0.0.1:9 takes about 2s
because Windows retries refused SYNs. The backoff test makes 5 real connection attempts even though it only checks arithmetic.

Reviewer probe (scratch script, not in repo): the lock was held by another `_SingleWriter` (the same thing happens when
the background pass is running) and `run_once()` was called on the starting status online=True,last_ok_at=123.0. Result:
`SyncStatus(online=False, last_ok_at=123.0, waiting=0, failed=0, last_error='sync_already_running')`.

## Findings

### MEDIUM-1 Lock contention is reported as "offline" and drives backoff
sync_loop.py:69-74 treats every ServerError as offline. server_sync.py `_SingleWriter.__enter__` raises
`ServerError(0, "sync_already_running")`. On Windows msvcrt.locking works per handle, so the conflict also happens inside one process.
- A UI-thread `run_once()` during a background pass, or a second Studio window/process on the same cache, publishes
  online=False even though the server is reachable. The probe above confirms this.
- In `_run` (sync_loop.py:86) the same result doubles the delay. Two loops on one cache folder can keep each other in
  backoff up to max_backoff_s.
Fix: handle `error.code == "sync_already_running"` separately. Keep `online` unchanged, do not back off (or retry after interval_s), and do not overwrite `last_error` with an outage code.

### MEDIUM-2 A sync_now() request can be lost (wake clear race)
sync_loop.py:87-88: `self._wake.wait(delay); self._wake.clear()`. Suppose `sync_now()` (or `stop()`'s `_wake.set()`) runs after `wait`
has returned on timeout but before `clear()`. The request is then erased. Offline, that can delay the user's
"sync now" by up to max_backoff_s (300s). stop() is not affected, because `_stop` is checked separately.
Fix: clear at the top of the loop before `run_once()` (`self._wake.clear(); status = self.run_once(); ...; self._wake.wait(delay)`).
A wake that arrives during the pass then still triggers the next pass.

### MEDIUM-3 stop()/start() lifecycle
- sync_loop.py:54-58: `stop()` does not tell the caller whether `join` timed out. A pass can take longer than 10s: the HTTP timeout
  applies per call, and catch_up can read up to 1000 pages. If it does, the thread is still running after stop() returns. It can still write the cache and call
  `on_status` after the Studio has closed the project or destroyed the widget.
- sync_loop.py:48-52: after a timed-out stop, `start()` sees `is_alive()`, does nothing and leaves `_stop` set. The old thread then exits and
  no loop is running, with no error. When the thread is dead, start() after stop() re-arms the loop (restart is
  allowed). That is acceptable but not documented or tested.
- start() has no lock, so two concurrent start() calls can create two threads. Low risk if only the UI thread calls it.
Fix: return `not self._thread.is_alive()` from stop() (or log it). In start(), wait for or refuse a thread that is still
stopping. Document that restart is allowed.

### LOW-4 Shared status is a read-modify-write without a lock
sync_loop.py:72,76,91: `replace(self.status, ...)` followed by assignment, run from both the loop thread and any caller of
`run_once()`. A stale lock-loser result can overwrite a fresh online result (last writer wins). Each assignment of the frozen dataclass is atomic in CPython,
so readers never see a torn value. Fixing MEDIUM-1 removes the main trigger.

### LOW-5 Status fields not refreshed on failure paths
- `failed` is recounted only on success (sync_loop.py:78). After an outage it shows the last online value. This is acceptable but stale.
- The generic `Exception` branch (sync_loop.py:75-77) does not refresh `waiting`. It reports `online=False` for local bugs (for example a KeyError
  on a malformed feed page or an OSError on the cache) with only the type name. That hides a server/data defect as an "outage"
  and backs off. Consider a distinct `online` state ("error") or keeping `online` as it was.
- `last_ok_at` IS preserved while offline (`replace` keeps it), which is correct. No test covers it: test_sync_loop.py:22-31
  uses two different SyncLoop instances, so the offline status never has a prior last_ok_at.

### INFO-6 run_once "never raises"
This holds for Exception subclasses. The queue glob in the except branch does not raise on a missing directory. clock() and
replace() are trivial. BaseException (KeyboardInterrupt/SystemExit) propagates, which is correct.

### INFO-7 Backoff sequence
With interval 15 and max 300, the waits are 30, 60, 120, 240, 300, 300... The first offline wait is already 2x the interval. Backoff resets to interval_s
on the first online pass (sync_loop.py:86), which is correct. sync_now() during an outage gives at most one extra pass per call: no
tight loop, because the wake is cleared after each wait. With a blackholed host each pass blocks for up to timeout_s per call.

### INFO-8 Catch-up after reconnect
In the first successful pass, flush() is followed by catch_up() in the same run_once (sync_loop.py:67-68). So "at once" holds per pass.
Without sync_now, the reconnect is only noticed when the current backoff timer ends (up to 300s). Note: flush() does
not raise on an unreachable server (it `break`s). The offline signal comes from catch_up's feed call. That is fine, but it means a
server returning 5xx/429 on commands while the feed works reports online=True with waiting>0. This is acceptable and should be shown in the UI.

### Tests (question 5)
- test_sync_loop.py:34-46: passes without `sync_now()` because interval_s=0.05, so it does not show that sync_now wakes the loop.
- test_sync_loop.py:49-68: replacing `_wake.wait` and setting `_stop` couples the test to private names. It is acceptable for a
  deterministic backoff check, but an injectable `wait`/`sleep` (like the existing `clock`) would be cleaner. Checking `_thread` at line 46
  is acceptable. The backoff test does not check the reset to interval after coming back online.
- Missing coverage: lock contention (MEDIUM-1), lost wake (MEDIUM-2), restart/stop-timeout (MEDIUM-3), last_ok_at kept
  across an outage on the same instance, the generic-exception branch, and the `failed` count after a 4xx refusal.
- The tests are not tautological. They use a real local server fixture (`base`) and real file locks.

## Studio wiring requirements (for the future Qt integration)
- `on_status` runs on the `packlab-sync` thread (sync_loop.py:94) or on whichever thread called run_once. The Studio
  must only emit a Qt Signal(object) from a QObject that lives on the GUI thread (queued connection), and must never touch widgets in the callback.
- The UI must call `sync_now()`, not `run_once()`. run_once performs blocking network I/O, and when contended it causes MEDIUM-1.
- Call stop() on project close or app quit before deleting or reusing the cache folder. Disconnect the signal first, because of MEDIUM-3.

## Authority / scope
No PackScan/Scan Master/Design Model, metric or provenance code is touched. There are no new dependencies and no secrets. The change is additive to accepted
server_sync behavior (test_server_sync.py all pass).
