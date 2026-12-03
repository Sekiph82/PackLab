# CLAUDE_PEER_REVIEW: PL-0505 desktop sync agent (PR #96), V02 re-review

Reviewer: Claude Code independent source reviewer (not the builder, not CHATGPT_AUDIT or CODEX_PEER_REVIEW).
Head: origin/feat/pl-0505-sync-agent fdf97659 (fix commit on top of 6a062788). Base: origin/feat/pl-0503-resumable.
Files in the fix: core/src/packlab_core/server_sync.py, server/src/packlab_server/store.py (feed high_watermark), tests/server/test_server_sync.py, plus a copy of the V01 review.

## Verdict: CHANGES_REQUIRED (one new HIGH introduced by the H1 fix)

## Tests run by the reviewer
- Temp worktree .claude/worktrees/rv-pl0505b at fdf97659: `pytest tests/server`, 59 passed in 14.71 s. The worktree was removed afterwards; it was clean before removal.
- V01 probes re-run: H2 (lost final-chunk answer) now returns the SHA. H3 (JSON object download) passes. M3 (cursor 999 on a restored feed) gives 1 refreshed, cursor 1. M2 (crash-left lock file) is no longer blocking.
- New probes: a 4-process concurrent enqueue race, a crash between claim and write, and a cross-process OS lock check.

## NEW HIGH
N1. An empty claimed queue file blocks the queue for good, and cross-process enqueue on Windows creates such files.

In server_sync.py:186-197, enqueue does three things in order:
1. claims `NNN.json` empty with O_EXCL (:190);
2. rewrites `queue.seq` (:196);
3. only then writes the command (:197).

flush() stops at the first empty file (:217-218: "claimed by enqueue, not written yet") and nothing ever cleans one up. So if anything raises or the process dies between step 1 and step 3, every later command waits forever. pending() hides the empty file (:210), so the user sees commands that never go out.

- Crash probe: enqueue #1 is fine, enqueue #2 is interrupted after the claim, enqueue #3 is fine. Three flushes all gave sent=0, waiting=2 after the first, and command #3 never went out.
- Race probe: 4 processes x 300 enqueues on the same cache folder on this Windows host, run twice. In each run every process got PermissionError on `queue.seq`, either reading it in _next_number (:202, Errno 13) or in os.replace inside _write_json (:300, WinError 5). That gave 14-33 errors per process. The runs left 68 and 45 empty claimed files, the first at #33 and #21, so the queue was blocked from that point. Per-process order of the commands that were written was preserved.

Windows does not allow os.replace onto a file another process has open (Python's open() does not use FILE_SHARE_DELETE), so `queue.seq` cannot be shared between processes this way.

Possible fixes, any one of which is enough:
(a) Drop queue.seq. Derive the number from max(existing queue and failed names) + 1, claim it with O_EXCL, and write the command into the claimed fd directly (fsync, no rename). Treat an empty file older than a few seconds as abandoned: flush deletes it and goes on.
(b) Hold the OS lock (or a separate enqueue lock) across claim + write and retry on PermissionError.
(c) Write the full command to `.tmp-*` first, then os.link/rename it into an O_EXCL-reserved name. Plus an abandoned-claim cleanup either way.

Also add a test that kills enqueue between claim and write, and a two-process enqueue test.

## MEDIUM (residual, related to N1)
N2. A failed record can be overwritten. failed/ copies keep the queue name (:232), and `queue.seq` can go backwards under the race above: a slower process writes a lower `next` after a faster one. Once the queue has drained, a number can then be used again, and a second refused command overwrites the earlier failed/NNN.json record. Fix (a) above, taking the max over the failed/ names as well, removes this.

## V01 findings: status at fdf97659
- H1 (clock-tick order): FIXED for one process; test_commands_keep_their_order_within_one_clock_tick. Across processes the fix is NOT safe on Windows (N1, N2).
- H2 (lost final chunk): FIXED (:142-148), probed. A leftover server upload session expires by TTL (minor).
- H3 (JSON objects): FIXED. Only `application/json` is parsed (:95-100), and objects are served as octet-stream (api.py). Probed.
- M1 (token host): FIXED (:71-75). A path must start with "/" and not "//", "@" is refused, and the origin is re-checked. Tested with "@evil", "//evil" and a relative path.
- M2 (lock): FIXED (:306-342). A msvcrt LK_NBLCK / fcntl flock is held for the whole run. Cross-process probe on Windows: the second process gets sync_already_running, and the lock is acquirable again after the holder process ends. An old lock file alone blocks nothing (test).
- M3 (feed reset): FIXED for a cursor beyond high_watermark (store.py feed, :253-258), probed. Known limit that remains: if the restored feed has already grown past the old cursor, the reset is not detected; only a feed epoch/ID solves that. If the rebuild is interrupted, the next run repeats it, which is safe.
- M4 (background process / automatic trigger / lock on local project storage): agreed out of scope. The docstring (:11) and commit say PL-0505 stays open. It must not be checked [x] on this PR.
- L1: FIXED (ServerError server_url_invalid, :52-57). It still imports private `_NO_REDIRECT_OPENER`, `_check_url`, `_origin` from erp_client (:30); acceptable, cosmetic.
- L6: FIXED (stall counter, :152-154).
- L2, L3, L4, L5: unchanged. L4 is now marked with a ponytail comment (:115). These are acceptable as known limits.

## Points checked and still correct
- Idempotent resend after a crash between apply and unlink.
- `.tmp-*` files are not picked up by the glob.
- 401/408/425/429/5xx/unreachable stop the flush; other 4xx go to failed and the flush continues.
- The cursor is written after the page's items.
- `_safe` UUID file names.
- Enqueue during a flush in the same process.

## Limits of this review
No CI/Actions run was inspected. The Linux fcntl path was not run; the lock was verified on Windows only. Race counts depend on the host.

## Addendum: head d4ec6e46 (merge of updated PR #95 at e66a6679)
- Verified that `git diff fdf97659 d4ec6e46` touches only server/src/packlab_server/store.py, tests/server/test_uploads.py and the PL-0503 review file. server_sync.py and test_server_sync.py are byte-identical (0 diff lines).
- Temp worktree .claude/worktrees/rv-pl0505c at d4ec6e46, since removed: `pytest tests/server`, 61 passed in 15.00 s. The H2 (lost final chunk), H3 (JSON object) and M3 (feed reset) probes still pass against the updated server. The server still answers a resent final chunk with 404 upload_not_found and still returns high_watermark (store.py:557-562).
- N1 and N2 are in unchanged client code (server_sync.py:186-204, :232), so they still apply. The verdict stays CHANGES_REQUIRED.
