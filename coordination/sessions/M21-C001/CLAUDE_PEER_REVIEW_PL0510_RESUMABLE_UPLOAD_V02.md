# CLAUDE_PEER_REVIEW PL-0510 resumable ERP artifact upload V02

- Reviewer: Claude Code peer reviewer (independent; did not write the implementation, the tests or TASKS.md)
- Scope: fix commit 052d9999 (`git diff 849e799a..052d9999`) in the context of the full change `git diff 62095d3d..052d9999`, branch `erp-resumable-upload`. Files: core/src/packlab_core/erp_client.py, server/src/packlab_server/erp_publisher.py, tests/core/test_erp_resumable_upload.py, tests/server/test_department_profiles.py, TASKS.md.
- ERP authority, read only via gh api at fmcg-erp-system@6296eef0: `backend/app/core/file_types.py` (MIME table) and `backend/app/services/ecosystem_artifacts.py` (`_ext_for`, `request_upload`). No ERP edits.
- Tests run by the reviewer: `pytest tests/core/test_erp_resumable_upload.py tests/core/test_erp_client.py tests/core/test_erp_qc_evidence.py tests/server/test_department_profiles.py` -> 82 passed (32.0 s); basetemp deleted.
- Reviewer mutation checks (on a `git archive HEAD` copy under .claude/scratch, deleted afterwards; worktree not touched):
  - M1 drop `progress[0] = max(...)` -> `test_a_slow_uplink...` fails (caught)
  - M2 drop the `end != size - 1` check -> `test_ready_before_the_last_chunk...` fails (caught)
  - M3 publisher without `file_name=` -> `test_outbox_delivers_once_after_erp_comes_back` fails (caught)
  - M4 `_ready` status check disabled -> 35 passed (NOT caught, see N1)
  - M5 idle break disabled -> 3 termination tests fail (caught)
- Fake ERP only; no live ERP (gate E3); no CI run inspected.

## Verdict: PASS_WITH_FOLLOWUPS

## V01 findings
- F1 RESOLVED. erp_client.py:418-445. The loop is now bounded by `UPLOAD_MAX_GRANTS = 400` (line 68), and only links that move nothing count: `progress = [best]` is set before the `try`, `_send_chunks` raises `progress[0]` only on a 202 whose offset moved forward (lines 486-488), and `idle` goes back to 0 when the call's highest confirmed offset rises. It cannot loop forever: each reset needs `best` to rise strictly, `best` is capped at `size`, and 400 rounds is a hard stop. Inside one link, the stall counter (lines 490-502) and `_offset_header`'s 0..size check bound the inner loop against ERP's real answers (see N3 for a misbehaving-server case). If `_grant` raises, `progress[0] == best`, so the round counts as idle. Correct.
- F2 RESOLVED. tests/core/test_erp_resumable_upload.py:351-440 adds slow-uplink progress, idle exhaustion (GET 403), stall, 409 without Upload-Offset, 413 (not retried, 1 grant), early READY, a 302 on the signed link (not followed), a file that really shrinks after the digest (the real chunk-read check fires, not a patched result), and the name and limit checks. M1/M2/M5 show the new tests fail when the guarded code is removed. Still not covered: grant failure being retried (N2) and the `_ready` status check (N1).
- F3 RESOLVED. erp_client.py:479-484 refuses a 200/201 on a non-final chunk (`upload_ready_early`, not retried); `_ready` (line 630) also refuses a final or /complete answer whose `status` is present and not `READY`. ERP 6296eef0 `_out` returns `status`, so this works against the real server.
- F4 RESOLVED in code. `_grant` now sits inside the `try` (line 424): a retryable grant failure (5xx/429/network) counts as an idle round and a fresh grant follows; non-retryable failures and `ErpContractError` (untrusted host) still end the call. No backoff between rounds (N4). No test (N2).
- F5 RESOLVED. TASKS.md:1099 no longer claims a merge or the wrong PR; it names the branch on top of 62095d3d. PL-0510 stays `[ ]` (TASKS.md:1011). The note already says "F1-F6 and P1 addressed" with V01 only; when it is updated it should cite this V02.
- F6 RESOLVED. erp_client.py:247-248 refuses `max_artifact_bytes` outside 1..1 GiB and `resumable_from_bytes < 1`; erp_client.py:284-285 (`upload_artifact`) now applies the size limit before both paths. One test covers the over-1 GiB case.
- P1 RESOLVED. erp_publisher.py:154-161 passes the revision's `file_name` (fallback: the digest), and `announced_file_name` (erp_client.py:618-626) keeps a name whose extension fits the media type or adds the first allowed one. `MEDIA_EXTENSIONS` (lines 71-82) matches ERP 6296eef0 exactly: `file_types.MIME` for the nine non-JSON types (jpeg: .jpg/.jpeg; step: .step/.stp), plus the `.json` special case in `_ext_for`, and it matches PackLab's contract 1.6.0 `artifact.media_type` enum one to one. Case: ERP lowercases the suffix, and so does the client. The test (test_department_profiles.py:282) checks the announced name on the wire, and M3 shows it catches a regression. The response `file_name` is now the announced name (it was the revision name before); for a correctly named revision they are the same, and ERP's release check (ecosystem_artifacts.py about line 323) compares only status, size and media type.

## Regression check
- Single-PUT path (erp_client.py:288-311) unchanged apart from the announced name and the size check; test_erp_client.py (svg uploads, 409 retry, trusted origins, device header) all pass.
- `upload_artifact` now raises `artifact_media_type_not_allowed` locally for a media type outside the contract enum (e.g. image/webp, which ERP's MIME table has but the PackLab contract does not). That is consistent with the contract; all in-repo callers use allowed types.
- `_headers` (line 636) handles responses without a header object (custom test openers); test_erp_qc_evidence and test_department_profiles pass.

## New findings (this review)

### N1 LOW - `_ready` status check is untested
erp_client.py:628-632. Disabling it (M4) leaves every test green. Add a fake-ERP case where the final chunk or /complete returns 200 with `status` other than READY.

### N2 LOW - grant retry (F4) is untested
erp_client.py:423-437. No test makes upload-requests answer 503/network error once and then succeed; moving `_grant` back out of the `try` would not fail any test.

### N3 LOW - inner loop not bounded against a server that alternates /complete 409 and a forward 202
erp_client.py:455-495. If /complete answers 409 with an Upload-Offset below size and the next PUT answers 202 with a forward offset, `stalls` resets to 0 and the loop can repeat on one link without limit (no grant, so `UPLOAD_MAX_GRANTS` does not help). ERP 6296eef0 cannot do this (the chunk that reaches T gets 200, not 202), so it only matters with a broken proxy or a future ERP change. Possible guard: count /complete 409s per link.

### N4 INFO - no backoff between rounds
erp_client.py:421-444. A network outage uses up the 4 idle rounds in a few seconds. The publisher's outer retry covers this; same as before the fix.

### N5 INFO - a name longer than 255 with a valid extension is not shortened
erp_client.py:624-626. Only names that get an extension added are cut to 255. A 300-character `x.stl` goes out unchanged and would fail ERP's schema check (maxLength 255) as a non-retryable error. Revision file names are bounded elsewhere, so this is not expected to happen.

### N6 INFO - progress is compared with the call's best offset
erp_client.py:439-440. If ERP loses parts in the middle of a call (cleanup runs after 24 h), uploading again below `best` counts as idle, and the call gives up after 4 links. The next publisher pass starts again at `best = -1`. Acceptable.

## Limits
Fake ERP only; no live ERP, no CI artifacts; ERP behaviour taken from 6296eef0 source reading; mutation checks were run on a temporary copy, not committed.
