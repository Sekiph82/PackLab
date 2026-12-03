# CLAUDE_PEER_REVIEW: PL-0505 desktop sync agent (PR #96), V01

Reviewer: Claude Code independent source reviewer (not the builder, not CHATGPT_AUDIT or CODEX_PEER_REVIEW).
Head: origin/feat/pl-0505-sync-agent 6a062788. Base: origin/feat/pl-0503-resumable 69a32334.
Diff: core/src/packlab_core/server_sync.py (+277), tests/server/test_server_sync.py (+96).
Requirement (TASKS.md:1004): separate local cache and durable command queue, single-writer lock on local project storage, automatic catch-up after reconnect, user-session background process first.

## Verdict: CHANGES_REQUIRED

## Tests run by the reviewer
- Temp worktree .claude/worktrees/rv-pl0505 (detached at 6a062788), `pytest tests/server`, PYTHONPATH="core/src;apps/windows-studio/src;server/src;.": 56 passed in 13.15 s. The worktree was removed afterwards.
- Reviewer probe tests (not committed, run against the real local server fixture `base`) reproduced findings H1, H2, H3, M2 and M3 below.

## HIGH
H1. The queue order is not durable on Windows. server_sync.py:157 names files `{time.time_ns():020d}-{uuid4}.json`, and flush/pending sort by name (:165, :171). On this host, 99,994 of 100,000 back-to-back time.time_ns() calls returned a duplicate. Ties are then broken by a random uuid4. Probe: 5 real back-to-back enqueues came out reordered in 1 of 50 runs, and with a forced tie 20 commands came out shuffled. An edit queued before a release (expected_version chain) can go out in the wrong order and then land in queue/failed as a 409. A wall-clock step backwards (NTP) reorders the queue too. Fix: a persisted monotonic sequence (for example max(existing seq)+1 under a small lock), or time_ns plus a per-process counter with a max(prev+1, now) rule. Add a test that enqueues N commands inside one clock tick.

H2. upload() fails when the answer to the final chunk is lost (server_sync.py:123-130). The server stores the object and deletes the upload folder on the last chunk (store.py:224-233). The resend of that chunk then gets 404 upload_not_found, which is neither offset_mismatch nor handled, so upload raises even though the object is stored. Probe: a lost answer on the final PUT gives `ServerError server_404_upload_not_found`. Fix: on 404 or upload_not_found after a PUT, call POST /v1/uploads again and accept `already_stored`. The resume test (test_server_sync.py:71-89) loses only the first PUT's answer, so it misses this case.

H3. object_bytes() cannot download any object that is valid JSON (server_sync.py:82-85, :99-103). call() runs json.loads on every body before checking the type, so a JSON asset (a Design Model export, a .json label file, even a file holding just `123`) comes back as dict or int and gets `object_digest_mismatch`. Probe: uploading b'{"a":1}', attaching it to an item and calling object_bytes raised server_200_object_digest_mismatch. Fix: object_bytes should take the raw bytes path, decided by a parameter or by Content-Type application/octet-stream, not by trying to parse.

## MEDIUM
M1. The token can go to another host (server_sync.py:72-74). The URL is `self.base_url + path` with no check that `path` starts with "/". Queued command paths come from enqueue callers and from JSON files on disk (:172-175). Probe: "https://packlab.example.com" + "@evil.example/v1/items" parses to host evil.example, and + ".evil.example/..." parses to packlab.example.com.evil.example. Both requests would carry the Bearer token. Fix: require path.startswith("/") and not "//", and re-check urlsplit(host, port, scheme) against base_url. Validate the path at enqueue as well.

M2. A crash blocks sync for up to an hour, and the stale takeover has a race (server_sync.py:258-274). A lock left by a dead process counts as fresh for STALE_LOCK_S = 3600 s (:31, :263). The PID is written (:270) but never checked. Probe: a lock holding a dead PID blocks flush with sync_already_running. In the takeover path (:268-269), two processes that both see a stale lock can both unlink and recreate it: B's unlink removes A's new lock, so both run. __exit__ (:274) removes the lock without checking ownership, so it can delete another process's lock. The mtime is never refreshed, so a run longer than an hour (catch_up allows up to 1000 pages) can be taken over while it is still running. Exceptions do release the lock (__exit__ always runs). Suggested fix: an OS file lock (msvcrt.locking / fcntl.flock) held on an open handle for the whole run. The OS frees it when the process dies, which removes the stale logic.

M3. A feed reset or restored server database is not detected (server_sync.py:199-215, with store.py:522-523). If the stored cursor is beyond the server's last seq, the server returns cursor=after and has_more=false, so the desktop silently skips every new event until seq passes the old cursor. Probe: cursor 999 with a new item gave 0 refreshed and the cursor stayed 999. This needs a feed epoch/ID from the server, or a client rule that cursor > server max means a full resnapshot. At minimum, record it as a known limit.

M4. Acceptance scope is not met for TASKS.md:1004.
  (a) There is no "user-session background process" and nothing "automatic": flush() and catch_up() are library calls, no loop, entry point, scheduler or reconnect trigger exists, and nothing outside the test imports server_sync.
  (b) The single-writer lock covers the sync cache folder (:170, :202), not "local project storage" as the requirement says. The module docstring (:9) explicitly separates the two.
  Either implement both, or narrow the task text with the coordinator before it is checked.

## LOW
L1. server_sync.py:28 imports the private `_NO_REDIRECT_OPENER` and `_check_url` from erp_client. Behaviour is right: the no-redirect opener is used (:76), and a 3xx goes to failed as a non-retry 4xx-class status. But _check_url raises `ErpContractError("erp_url_must_be_https")` for a PackLab Server URL, which is the wrong error type and message for this client. Move both into a small shared http helper, or make them public.
L2. A non-UUID item_id in the feed makes _safe (:236-238) raise ValueError, which is not ServerError. catch_up then stops without advancing the cursor and gets stuck on the same page for good (a poison page). The server only issues UUIDs today, so this is low. Path traversal is correctly prevented.
L3. catch_up returns after max_pages while has_more is still true, without telling the caller (:204-214). Return or report has_more.
L4. object_bytes holds the whole object in memory and json.loads a copy of it; the server allows objects up to 8 GiB (store.py:32). Stream to a temp file and hash while writing, at least for mesh/scan assets.
L5. Failed commands have no requeue or retry API. 409 conflicts, such as a checkout held by another user, need a person to act and cannot be retried in code. Moving 4xx to failed and continuing is defensible because later commands cannot reference ids the server has not issued. Note that a dependent later command will then also fail.
L6. The upload loop (:120-130) has no progress bound. It cannot spin with this server (every resume comes from the server's count), but it should give up if the offset fails to advance after a resume.

## Points checked and found correct
- Crash between the server applying a command and path.unlink(): the resend carries the same Idempotency-Key (:159, :175). The server stores the answer in the same transaction (store.py:284-300) and never purges idempotency rows, so it replays and does not run the command twice. test_queued_changes_wait_offline_and_go_out_once (:29-40) is a valid simulation of this case. Caveat: the key is per principal, so a resend after the user changes would run again.
- The atomic write temp files are ".tmp-XXXX" with no suffix (:242), so glob("*.json") never picks them up. The failed/ subfolder is not matched by the non-recursive glob.
- 401/408/425/429/5xx/unreachable stop the flush and keep order (:178-179). Other 4xx (403, 409, 422) go to queue/failed with the server envelope and the flush continues.
- The cursor is saved only after that page's items are refreshed (:212). A refresh error other than 404 propagates before the cursor is written, so the page is retried. A 404 removes the cached item (no longer visible to the role).
- Enqueue during a flush is safe: atomic replace, and the flush works on a snapshot list. New files go out on the next flush.
- Changes to the file during an upload are caught by the server (sha mismatch 422, chunk/size errors 400) and do not corrupt anything.

## Test adequacy
The tests run against a real local server and are not tautological, but they miss H1, H2, H3, M1, M2 and M3. There is no test for: ordering within one clock tick, a lost final-chunk answer, downloading a JSON object, rejecting a bad path or host, taking over a stale or crashed lock, a 401 stopping the flush, or a 409 going to failed.

## Limits of this review
No CI/Actions run was inspected for this PR. No real-app check was done (there is no UI surface). The 1/50 reorder rate depends on the host clock.
