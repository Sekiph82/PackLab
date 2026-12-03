# CLAUDE_PEER_REVIEW - PL-0503 resumable uploads - V01

- PR #95, branch feat/pl-0503-resumable, head 69a32334, base origin/main 90c84021
- Diff: server/src/packlab_server/api.py (+20/-2), server/src/packlab_server/store.py (+101), tests/server/test_uploads.py (+73)
- Reviewer: independent Claude reviewer. These findings are my own, not the builder's or tester's.
- Verdict: **CHANGES_REQUIRED** (no critical or high findings; 3 medium, fixes are small)

## Tests run
- A temp worktree at head 69a32334 (since removed). `python -m pytest tests/server` gave **51 passed in 8.70s**.
- Probe script against LibraryStore on Windows 11. Results are in the findings below.

## Findings

### M1 (Medium): no cap on sessions or reserved bytes, and the sweep slows quadratically under the global lock
- store.py:172-190: `begin_upload` accepts any number of sessions, each declaring up to 8 GiB (MAX_UPLOAD_BYTES). It never checks a per-user count, the total declared bytes or free disk space.
- store.py:180 and 254-263: every `begin_upload` runs `_expire_uploads()` under `self._lock`. That reads every session's meta.json, so the cost is O(n) per call and O(n^2) in total.
- Measured: 300 sessions took 4.9 s. A 2000-session loop made only 1841 sessions in about 10 minutes before I killed it, and it slowed down as it went.
- POST /v1/uploads has no Idempotency-Key (api.py:120-124). A client that retries the POST leaks a session each time, and each leak lasts 24 h.
- Fix: cap open sessions per user, for example 32, and the total declared bytes per user. Return 429 or 507 when a cap is hit. Optionally sweep only every N calls or on a timer.

### M2 (Medium): SHA-256 of up to 8 GiB is computed while the whole store is locked
- store.py:206-232: the final chunk re-reads and hashes the whole data file inside `with self._lock`. Each chunk's fsync (line 217) also runs under the lock. Every other store call, including all SQLite reads and writes, waits on the same RLock.
- Measured: a 256 MiB final hash blocked a concurrent `list_items` for 0.30 s. This grows linearly, so expect about 10 s or more for 8 GiB, longer on a cold cache. Any upload-role user can stall the whole server once per upload.
- This is not a deadlock. The lock is reentrant, no other lock is involved, and the 16 MiB body is read from the socket before the lock is taken (api.py:131). So a slow client does not hold the lock.
- Fix: under the lock, check the offset, append and mark the session finalizing. Release the lock, hash, then take the lock again to replace the file and clean up. Alternatively, keep a per-session lock and the global lock only for the meta and replace steps.

### M3 (Medium on Windows): `os.replace` lacks the error handling `put_object` has
- store.py:229-231: `if not target.exists(): os.replace(data, target)`. The one-shot `put_object` (store.py:153-169) runs without the lock, so the target can appear between the check and the replace (a TOCTOU race). If a reader has the target open at that moment (`_send_object` streams it, api.py:262), Windows raises PermissionError.
- Reproduced with a forced race: `PermissionError [WinError 5] Access is denied`. The API turns this into 500 internal_error, and the session folder stays behind. When the client retries, it gets **400 upload_exceeds_declared_size** because received already equals size, which is misleading.
- `put_object` already covers this case with `except OSError: if not path.exists(): raise`. Apply the same guard here, then always remove the folder and return complete.
- Two users finishing the same sha at the same time is safe. Both go through the lock, and the second one sees `target.exists()` and only cleans up.

### L1 (Low): TTL counts from creation, not from the last activity
- store.py:249 and 259: an upload that is still active is deleted 24 h after it was created. An 8 GiB upload slower than about 100 KB/s can never finish. Consider refreshing `created` (or a `touched` field) on each append.

### L2 (Low/Info): the store accepts upload IDs that are not in canonical form
- store.py:242: `uuid.UUID(upload_id)` accepts `{...}`, `urn:uuid:...` and 32 hex characters with dashes anywhere. The probe got 404 for all of these, and the HTTP regex at api.py:27 (`[0-9a-f-]{36}`) blocks `:`, `/` and `\`. So there is **no path traversal**, but a direct store caller could pass a name containing `:`, which is an NTFS alternate data stream. Use `if str(uuid.UUID(upload_id)) != upload_id: 404`.

### L3 (Info): a corrupted meta.json gives a 500
- store.py:249: `float(meta["created"])` and `meta["size"]` are not guarded against KeyError or TypeError, unlike `_expire_uploads` (line 260). This only matters if someone tampers with the files on disk. meta.json is written only by the server, and its sha is checked again by `_object_path` at line 225 before use. So a crafted meta cannot escape the folder.

### L4 (Info): durability
- The data file is fsynced on each chunk (correct). meta.json is not fsynced, and neither is the parent directory after `os.replace`. After a crash, a torn meta.json is swept as stale and a lost rename means the client re-uploads. Both are safe, so this is acceptable.

## Points checked and found correct
- The sha is validated before use. `begin_upload` calls `_object_path(sha)` at store.py:175, which rejects anything that is not 64 lowercase hex characters (400 invalid_sha256), before any folder exists.
- The final hash covers the right bytes. Appends are serialized under the lock and the offset must equal the current size (line 210), so the data file is the exact concatenated content.
- A crash part-way through a chunk leaves a valid prefix. GET reports the true `received` and the client resumes from it. A partial write caused by a full disk gives 500, and the upload can still be resumed.
- On a hash mismatch, the folder is removed and no object is created (lines 226-228). The test checks this with GET /v1/objects returning 404.
- Authorization: `_need(who, "upload")` guards all three routes before the method check (api.py:121 and 126). Only design and admin have upload (auth.py:16-24), so warehouse, production and qc get 403. Another user's session gives 404 (store.py:246), so its existence is not revealed.
- Limits: a chunk over 16 MiB gives 413 before the body is read (api.py:131, `_raw`). An empty chunk gives 400. A missing offset (default -1), a negative offset or an offset past the end gives 409 with the true count. A non-integer offset gives 400. A size of 0, a negative size or more than 8 GiB gives 400. Sizes must be real integers (bool is rejected by `type(...) is int`).
- Visibility: a finished upload is just an object with no revision pointing at it. `object_visible` (store.py:525) returns False for every role until a revision references it, which is the same as the existing one-shot POST /v1/objects. Draft gating (`read_drafts`) is unchanged. The `already_stored` answer reveals whether a sha exists, but only to upload roles, which already have read_drafts. Referencing content by hash alone was already possible through `_check_assets`, so nothing new is exposed.

## Test adequacy (tests/server/test_uploads.py)
The tests are not tautological: they go through real HTTP and real store state. They miss these cases:
- warehouse PUT and POST giving 403 (only GET is tested, line 47);
- another user over HTTP (only the store level is tested, line 64);
- missing or negative offset, an empty chunk, a 16 MiB+1 chunk giving 413, and an invalid sha in POST giving 400;
- checking that the stored object's bytes equal DATA (it is only inferred from `already_stored`);
- the uploaded object being unreadable through GET /v1/objects until a revision references it;
- any concurrency or race test (M2 and M3), the per-user cap (M1, missing), or a partial chunk followed by a resend;
- the session folder being removed after a mismatch.

## Required before acceptance
1. M1: cap sessions and declared bytes per user, and add a test.
2. M3: wrap `os.replace` in the same `OSError`/`exists()` guard as `put_object`, and add a test.
3. M2: move the final hash out of the global lock, or record a `ponytail:` ceiling with an explicit owner decision. My recommendation is to fix it.
4. Add the missing negative-path tests listed above, at least the warehouse PUT/POST 403, the 413 chunk and the offset cases.
