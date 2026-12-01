# CLAUDE_PEER_REVIEW PL-0508 ERP change-feed sync (PR #86) V01

Reviewer: Claude Code independent peer reviewer (not builder, not CHATGPT_AUDIT, not CODEX_PEER_REVIEW)
PackLab head: a0a3564b6cf84060d819d331cee4b60203a7d29f (feat/pl-0508-erp-feed-sync); base origin/main 652e09269bd8
ERP reference: Sekiph82/fmcg-erp-system d9dbc926915cbd2e05ad79b736fa65b935d6524c
  backend/app/services/ecosystem_feed.py, backend/app/api/v1/endpoints/ecosystem_sync.py, backend/app/services/ecosystem_identity.py

## Verdict: PASS_WITH_FINDINGS

The snapshot-then-follow algorithm is correct against the real ERP. No finding loses or double-applies an event.
Findings 1-3 are robustness/scale problems. Fix them before a UI or long-running consumer relies on this; they do not block the PR.
GitHub Actions: Locked Python quality was still pending when I checked (signing-material scan passed). NOT_VERIFIED; the coordinator must confirm it before acceptance.

## My own evidence (reproduced, not taken from the builder)
- pytest tests/core/test_erp_sync.py tests/core/test_erp_client.py tests/core/test_erp_contract.py: 70 passed (8.7 s, project .venv)
- ruff check (0.16.8) on the 4 changed files: all checks passed
- ruff format --check --config "format.line-ending = 'auto'" (CI form): 4 files already formatted
- mypy erp_sync.py erp_client.py: no issues
- Scratch probe (scratchpad/probe_0508.py, not in the repo):
  - Tombstone before snapshot: a stale local s1 was dropped when the snapshot replaced the projection. CONFIRMED correct.
  - Snapshot-page 410: sync raised cursor_expired with no retry (Finding 2).
  - A feed that always answers 410: raised after exactly 2 snapshots, so it is bounded.
  - The save right after the snapshot wrote high_watermark=0 (Finding 5).
  - os.replace while another handle had the projection open on Windows: PermissionError WinError 5 (Finding 1). No temp file was left.

## Correctness checks against ERP (confirmed OK)
- as_of / resume: ERP create_snapshot sets as_of_sequence = high watermark after sequence_pending (advisory lock) and resume_cursor = encode(high). snapshot_page filters on sequence <= as_of. New commits always get numbers > high. PackLab load_snapshot sets last_sequence = as_of and cursor = resume_cursor. There is no window between the two, and nothing is applied twice; apply_page also skips sequence <= last_sequence.
- Pruning vs open snapshot: the prune deletes only events superseded by a later event committed more than 30 days ago (SYNC_FEED_RETENTION_DAYS). The snapshot TTL is 60 min, so rows <= as_of cannot be pruned while the snapshot is open.
- Gaps: ERP answers 410 when kept != high - after, so a feed page after a valid cursor has no holes. FeedGap is a defensive path; rebuilding from a snapshot is a safe reaction.
- Loop bounds: 410 and FeedGap each allow at most 2 snapshots in total, then raise. The pages counter bounds the normal path. It cannot spin.
- 410 envelope: ERP _feed_call returns {"error","code":"cursor_expired","detail":<str>,"retryable":false}. client._error takes code from the top level. Verified.
- Tombstones: ERP snapshots exclude tombstoned records. load_snapshot replaces self.records wholesale, so records tombstoned before the snapshot are dropped locally. Verified by probe.
- Versions: ERP version = max(prior version)+n, and the latest event per record is never pruned, so versions keep rising. _apply ignores <=, which is fine.
- Company binding: there are three checks: the file's company_id in load_projection, page/event company_id in apply_page, and the manifest company_id in load_snapshot. ERP cursors also embed the company (a foreign cursor gets 422).
- Manifest: ERP lists all 8 FEED_ENTITIES with pages = ceil(count/500) (0 when empty). snapshot_events iterates exactly those pages. Page numbering starts at 1 in both.
- Scope: ERP grants requested ∩ account scopes, so adding feed.read to the default scope is harmless on the ERP side.

## Findings

1. MEDIUM - core/src/packlab_core/erp_sync.py:70 os.replace on Windows fails while any reader holds the file.
   Python's open() on Windows does not pass FILE_SHARE_DELETE, so a concurrent load_projection or app read during the replace raises PermissionError WinError 5. I reproduced this.
   The applied page is then lost in memory and sync aborts. The saved cursor makes the retry idempotent, so no data is corrupted, but a reader polling the file makes sync fail intermittently.
   Fix: a short bounded retry/backoff on PermissionError around os.replace. Also document single-writer and add a lock file, because two concurrent sync processes can overwrite a newer state with an older one. That stays consistent but regresses the cursor.

2. MEDIUM - erp_sync.py:108 / 142-150 snapshot expiry (410) during snapshot paging is not handled.
   _load_snapshot is outside the try, so a cursor_expired from snapshot_events (ERP snapshot_page: "The snapshot has expired; take a new snapshot") propagates straight out of sync. The task brief names this path, and ERP explicitly expects the client to take a new snapshot.
   Fix: catch cursor_expired around _load_snapshot inside the same "snapshots < 2" budget. The projection is unchanged in that case, because load_snapshot is all-or-nothing and the events are collected first.

3. MEDIUM (scale) - erp_sync.py:110/127 + erp_client.py:223 the whole projection is rewritten after every page, and the snapshot is fully materialised.
   Each feed page (<=500 events) rewrites the full JSON with sort_keys and fsync. Catching up N pages costs O(N x projection size). For example, 100k records at about 1 KB each is about 100 MB per save. snapshot_events also builds one list of every record, then load_snapshot builds a second dict, so peak memory is about 2x the projection.
   This is acceptable for current master-data sizes, but nothing bounds or measures it. Either save every K pages or by elapsed time (the cursor stays consistent because the save is atomic and applying is idempotent), or record the ceiling in a `ponytail:` comment and a size note in the task evidence.

4. LOW - erp_client.py:208-209 docstring: "A pruned or foreign cursor raises ... cursor_expired (410)".
   ERP decode_cursor answers 422 validation_failed for a foreign or garbled cursor, and that is not recovered. Correct the docstring. Optionally treat 422 on a stored cursor like expiry, or leave the hard failure and say so.

5. LOW - erp_sync.py:110 the save right after the snapshot writes high_watermark = previous `high` (0 on first sync) instead of the manifest as_of_sequence.
   If the process dies before the first feed page, the file reports high_watermark 0 with last_sequence = as_of. Pass the manifest's as_of_sequence.

6. LOW - erp_sync.py:128-131 MAX_PAGES_PER_SYNC exhaustion raises erp_sync_page_limit_reached even though progress was saved.
   A legitimately large backlog (more than 5M events) looks like an error. Return a report with lag > 0 instead, or document it. There is no test.

7. LOW - semantic inconsistency in inactive records.
   Following the feed keeps tombstoned records as inactive. They also appear in records_of(active_only=False), with data {} if the record was never seen. After a snapshot they disappear entirely, so active_only=False output depends on which sync path ran. Document it, or drop tombstoned records in _apply for parity.

8. LOW (test fidelity) - tests/core/test_erp_sync.py and test_erp_client.py mocks diverge from ERP:
   - The cursor format is "c.N", not base64 v1:company:seq. That is harmless because the client treats cursors as opaque.
   - The HTTP mock snapshot page returns every event of the entity (all versions, tombstones included) and ignores page, snapshot_id and expiry. ERP returns the latest upsert per record, 500 per page.
   - The mock manifest lists only the entities present, with count=1 and pages=1. ERP lists all 8 entities, with pages=0 for empty ones.
   - FakeErp uses entities: [] and overrides snapshot_events, so multi-page snapshot paging in the client is never exercised.
   - The gap test (skip_sequence) is a state ERP cannot produce. That is fine as a defensive test.
   Untested: tombstone-before-snapshot drop, snapshot-page 410, exhaustion after 2 snapshots, page limit, format_unknown, multi-page snapshot. Add at least the tombstone-before-snapshot test and a multi-page snapshot (pages=2) through the HTTP client.
   The tests are not tautological, but they are labelled "MOCK", correctly, and are not ERP integration evidence.

9. INFO - erp_client.py:97 default scope now requests feed.read.
   ERP intersects requested and account scopes. A strict IdP (Entra invalid_scope) could still reject a token request that names a scope the app is not assigned. That would also break release import for accounts without feed.read. Consider passing scope explicitly per use.

10. INFO - erp_sync.py:64-73 there is no directory fsync after the replace. This is irrelevant on NTFS. On POSIX the rename may not be durable across power loss; the result is still an old-or-new file, never a torn one. Acceptable.

## Limits
- I did not run against a live ERP. The ERP behaviour above comes from reading its source at d9dbc926.
- CI Locked Python quality was pending at review time: NOT_VERIFIED.
