# CLAUDE_PEER_REVIEW: PL-0505 desktop sync agent (PR #96), V03 re-review

Reviewer: Claude Code independent source reviewer (not the builder, not CHATGPT_AUDIT or CODEX_PEER_REVIEW).
Head: origin/feat/pl-0505-sync-agent d6e40d01. The sync-agent fix under review is d168989d. The PR #95 V02 merge (e90c2af9) was not reviewed here, as instructed.

## Verdict: PASS for the PL-0505 sync-agent code at this head (queue, client, lock, catch-up)
PL-0505 itself must stay OPEN. M4 (user-session background process, automatic reconnect trigger, lock on local project storage) is not implemented, and the module docstring and commit say so.

## Tests run by the reviewer
- Temp worktree .claude/worktrees/rv-pl0505d at d6e40d01, since removed: `pytest tests/server`, 66 passed in 17.50 s.
- Enqueue-only race, 4 processes x 300 on one cache folder on Windows: 0 errors, 0 empty files, 1200 numbered files, every process's commands in order. At V02 the same probe gave 14-33 PermissionErrors per process and 45-68 empty claims.
- Enqueue plus flush race, run twice: 4 enqueuing processes x 300, with a flush loop running in a fifth process the whole time (695-777 flushes). The stub server refused every command with i % 37 == 5 with 409. Result both times: sent 1168 (expected 1168), failed records 32 (expected 32, so no failed/ name was reused or overwritten), 0 left in the queue, 0 temp files left. For each process, the sent sequence was exactly the expected list: in order, no loss, no duplicates.
- Crash probe:
  (A) Interrupted inside the temp write, before numbering: enqueue raises to the caller, no numbered file appears, and the temp file is removed by the finally block.
  (B) Interrupted after os.link, before the temp file is unlinked: the numbered file is complete, and the one leftover `.tmp-*` is removed by flush once it is older than 1 h.
  Then flush sent [0, 2, 3] in order, and no empty or blocking file ever existed.
- os.link on Windows: the hard links were made in %LOCALAPPDATA%\Temp on C:. It succeeded thousands of times, and FileExistsError was raised and handled under contention. FAT/exFAT do not support hard links, so this confirms NTFS behaviour. I did not run a separate volume-type query because the tool policy denied it.

## Analysis: ways to lose or reorder a command (server_sync.py, d168989d)
- Lose. A numbered name appears only by os.link of a complete, fsynced temp file (:192-205). A crash before the link raises to the caller, which knows the command was not queued. A crash after the link leaves a complete command. The old empty-claim block is gone: the `st_size == 0` break was removed from flush and pending.
- Reorder within one process. Each enqueue numbers above max(queue and failed/ names) (:208-210). The previous command from the same process is either still present, so the new number is higher, or already sent, so order does not matter. Confirmed by the flush-concurrent probe.
- Across processes there is no defined order, and none is promised. A link collision moves to the next number with FileExistsError (:199-203).
- Failed records. Numbers are taken above the failed/ names too, so `failed/NNN.json` is never overwritten. That holds unless a user deletes failed/ records and a refused command later reuses the same number, which is harmless.

## Residual (LOW, not blocking)
- R1. Numbering restarts at 1 once both the queue and failed/ are empty. That is harmless, because the Idempotency-Key is a per-command uuid4 and not tied to the number.
- R2. The cache root needs a filesystem with hard links: NTFS, ext4 or APFS, not FAT/exFAT. On FAT/exFAT, enqueue raises OSError, so no command is lost silently. Document that the cache folder should be under %LOCALAPPDATA%.
- R3. After the link, the directory entry is not fsynced, so a power loss just after enqueue returns could lose the entry on some filesystems. Acceptable on NTFS, which journals metadata.
- R4. Stale temp cleanup runs only inside flush and only after 1 h, which is fine. A leftover temp file from crash B is a second hard link to a command that is already queued; deleting it does not touch the queued command.
- Unchanged from V02: M3 limit (feed restored past the old cursor is not detected without a feed epoch), L2-L5, and M4 out of scope.

## Status of all review findings
- FIXED: H1, H2, H3, M1, M2, M3 (cursor beyond high_watermark), L1, L6, N1, N2.
- OPEN by agreement: M4, so PL-0505 stays unchecked.
- Known limits: L2-L5, R1-R4.

## Limits of this review
No CI/Actions run was inspected. The Linux fcntl lock path was not run. The probes used stub clients for the race and crash checks, and the real local server for the test suite.
