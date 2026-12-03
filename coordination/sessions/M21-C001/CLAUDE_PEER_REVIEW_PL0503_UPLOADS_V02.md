# CLAUDE_PEER_REVIEW - PL-0503 resumable uploads - V02

- PR #95, head e66a6679 (fix commit on top of 69a32334), base origin/main 90c84021
- Reviewer: independent Claude reviewer. These findings are my own.
- Verdict: **CHANGES_REQUIRED**. One HIGH finding is new: a race this fix introduced, which I reproduced. One MEDIUM finding is new: memory that grows without limit.

## Tests run
- A temp worktree at e66a6679 (since removed). `pytest tests/server` gave **53 passed in 9.31s**.
- Probe script on Windows 11 against LibraryStore:
  1. `list_items` while the final chunk of a 256 MiB upload is processed: the final chunk took 0.32 s and `list_items` waited **0.0001 s**. In V01 it waited 0.30 s. **M2 is fixed.**
  2. 10000 GET status calls for unknown upload IDs: `_session_locks` grew **0 -> 10000**.
  3. One thread appended 3000 chunks of 4 KiB to one session while another thread ran `_sweep_uploads` in a loop: **after 16 chunks, append failed with StoreError upload_not_found**. The sweep had deleted a live session.
  4. Caps: the global cap returns 429 at exactly 256 sessions. The per-user byte cap returns 429 after 2 x 8 GiB. The per-user count cap is covered by the test.

## Findings

### H1 (High, new): the sweep deletes a live upload while a chunk is being written
- store.py:233-234: `append_upload` rewrites meta.json on every chunk with `Path.write_text`, which truncates the file and then writes it. That is not atomic. It holds only the session lock.
- store.py:282-294: `_sweep_uploads` runs from any user's `begin_upload` and holds only `_uploads_lock`, not the session lock. When it reads a truncated or empty meta.json, `json.loads` raises ValueError. The code then sets `stale = True` (line 291), calls `shutil.rmtree(folder)` (line 293) and pops the session lock (line 294).
- Reproduced (probe 3): the active session was deleted after 16 chunks. In real use, any user starting an upload can wipe another user's active multi-GB upload. All of its progress is lost and the client gets 404. Popping the lock at line 294 can also leave an in-flight append on a lock that is no longer in the dict.
- Fix, either:
  - (a) in the sweep, skip sessions whose lock is held: `lock = self._session_locks.get(name); if lock and not lock.acquire(blocking=False): keep it`. Only treat an unreadable meta as stale if the folder's mtime is also older than the TTL. Or:
  - (b) write meta.json atomically (temp file in the same folder, then `os.replace`). On Windows that can collide with the sweep's read, so (a) is the robust fix.
  - Add a threaded regression test like probe 3.

### M4 (Medium, new): `_session_locks` grows without limit
- store.py:262-264: `_session_lock()` calls `setdefault` before the ID is checked or the folder is known to exist (store.py:208 and 220). Entries are removed only when an upload completes, its hash mismatches, or the sweep deletes its folder. Each of these leaves an entry behind for good:
  - a GET or PUT on an unknown ID, another user's ID or a non-canonical ID;
  - a request after an upload is complete;
  - an upload that `_upload` expires (store.py:278 deletes the folder but does not pop the lock).
- Reproduced: 10000 unknown-ID GETs created 10000 entries. Any user with upload rights can grow server memory without limit.
- Fix: use a fixed set of striped locks, for example `self._stripes[hash(upload_id) % 64]`, which needs no cleanup. Or create the lock only after the folder exists, and pop it on every 404 or expiry path.

### L5 (Low): the tests do not cover the new concurrency design
- `test_caps_activity_expiry_bytes_and_a_busy_target` is named for bytes but never tests the byte cap or the 256 global cap.
- No test runs threads (sweep against append, or `list_items` during a final hash).
- 413 for an oversize chunk, a negative or missing offset, and the size of the lock dict are still untested.
- The monkeypatched replace test is valid. It covers the Windows guard that fixes M3.

### Info
- This fix commit also adds my V01 report to the repo at `coordination/sessions/M21-C001/CLAUDE_PEER_REVIEW_PL0503_UPLOADS_V01.md`. That is fine as evidence, but it is the coordinator's copy, not a re-signed review.
- Two sessions for the same sha finishing at the same time are no longer serialized, because each has its own lock. Both may call `os.replace` onto the target. The contents are identical and the new guard (store.py:247-251) catches the Windows error, so this is acceptable.

## V01 findings re-checked
- M1 caps: **FIXED.** 8 sessions and 16 GiB per user, 256 in total, 429 over the cap (store.py:184-192). The sweep is now bounded at 256 entries.
- M2 library lock during file work: **FIXED.** Measured 0.0001 s, and the DB lock is not used in any upload path.
- M3 Windows replace guard: **FIXED** (store.py:247-251, plus a test).
- L1 TTL: **FIXED.** Expiry counts from `touched`. That per-chunk meta rewrite is what causes H1.
- L2 canonical ID: **FIXED** (store.py:268, plus a test).
- L3 corrupted meta: **FIXED** (KeyError and TypeError are caught, giving 404).
- No regression found in authorization, sha validation, offset handling or object visibility.

## Required before acceptance
1. H1: the sweep must not delete a session that is in use. Add a threaded regression test.
2. M4: bound the session-lock dict, for example with striped locks. Add a test.
