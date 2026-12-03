# CLAUDE_PEER_REVIEW - PL-0503 resumable uploads - V03

- PR #95, head e90c2af9 (on top of e66a6679 and 69a32334), base origin/main 90c84021
- Reviewer: independent Claude reviewer. These findings are my own.
- Verdict: **PASS**. No critical, high or medium findings remain. Two low notes follow, and neither blocks the merge.

## Tests run
- A temp worktree at e90c2af9 (since removed). `pytest tests/server` gave **56 passed in 11.21s**. I ran `tests/server/test_uploads.py` 3 more times and got 8 passed each time, so I saw no flakiness.
- probe2.py, re-run as probe3v.py, on Windows 11:
  1. `list_items` while a 256 MiB upload is finished: the final chunk took 0.29 s and `list_items` waited 0.0001 s.
  2. 10000 unknown-ID status calls: the session locks stayed at **64 -> 64**.
  3. Sweep running in a tight loop (54946 sweeps) during 3000 appends to one session: **all 3000 succeeded, no error**. On V02 the same probe failed after 16 chunks.
  4. Caps: the total cap returns 429 at 256, and the per-user cap returns 429 at 16 GiB.
  5. New: two live sessions on the same stripe. A status call for B waited **0.41 s** while A's 256 MiB final hash ran.
  6. New: with all 8 of one user's session stripes held busy, `begin_upload` opened a **9th** session for that user.

## V02 findings re-checked
- **H1 FIXED.**
  - The sweep acquires each session's stripe without blocking and skips the session if the stripe is busy (store.py:287-289). It reads meta.json while holding the stripe (store.py:290-306).
  - `append_upload` writes meta.json atomically through `_replace_text`, which writes a temp file and then calls `os.replace` (store.py:235, 649-658).
  - An unreadable meta.json counts as stale only if the folder mtime is older than the TTL (store.py:296-301).
  - `upload_status`, `append_upload`, the expiry in `_upload` and the sweep now all handle a given session under the same stripe lock.
  - `begin_upload` writes the first meta.json non-atomically, but it holds `_uploads_lock`, which the sweep also holds. So the sweep can never see a half-written meta.json.
- **M4 FIXED.** There are 64 striped locks, chosen by the sha256 of the ID (store.py:113 and 261-263), so nothing grows with client requests.
- **L5 mostly FIXED.**
  - A threaded test runs the sweep against appends. It is discriminating: V02 failed this pattern within 16 chunks, and the test runs 200.
  - The byte cap and the total cap are tested, and so is 413 over HTTP.
  - The lock-count assertion `len(store._session_locks) == 64` is close to tautological for a list. It only guards against someone going back to a dict.

## Deadlock analysis
- Only two lock types are used: `_uploads_lock` and the 64 stripe locks. The library lock `_lock` is not used in any upload path.
- Order: `begin_upload` takes `_uploads_lock`, then only tries stripes without blocking. `append_upload` and `upload_status` take one stripe and never take `_uploads_lock` or a second stripe.
- No thread ever holds a stripe while waiting for `_uploads_lock`, and no thread blocks on a stripe while holding `_uploads_lock`. There is no lock cycle, so **no deadlock is possible.**

## Remaining notes (Low, not blocking)
- **L6: the per-user cap undercounts when stripes are busy.** store.py:289 counts a session on a busy stripe as `{"user": None, "size": 0}`. While a user's own appends keep their stripes busy, their sessions do not count against their own cap (probe 6 opened a 9th session). The total cap of 256 still bounds disk use, so the impact is small.
  - Fix: meta.json is now written atomically, so a busy-stripe session can be read without the lock for counting, while still never being deleted.
- **L7: sessions on the same stripe wait for each other.** Up to 256 sessions share 64 stripes. While one session finalizes, the others on its stripe wait for the whole SHA-256: 0.41 s at 256 MiB, so roughly 10-15 s at 8 GiB. This affects only latency, not correctness, because clients retry.
  - Add a `ponytail:` comment naming this ceiling. The upgrade path is to hash outside the stripe after marking the session as finalizing, or to use more stripes.
- Info: an antivirus scanner holding meta.json open on Windows could make `_replace_text`'s `os.replace` fail. That chunk is already fsynced, so the client gets 500 and resumes from GET status, and no data is lost.

## Carried forward and still correct
Authorization (403 without upload rights, 404 for another user's session), sha validation, canonical IDs, offset, chunk and size limits, cleanup on mismatch, the Windows replace guard, expiry counted from the last chunk, and object visibility (a finished upload is invisible until a revision references it).
