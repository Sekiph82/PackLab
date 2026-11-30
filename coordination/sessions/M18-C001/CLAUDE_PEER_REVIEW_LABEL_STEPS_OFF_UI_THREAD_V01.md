# Labels: Suggest zone / Add label zone off the UI thread (PR #64) - peer review V01

Date: 2026-11-30. Implementer: Claude Code main session. Reviewer: packlab-reviewer subagent
(separate, read-only; two passes). Status: CLAUDE_PEER_AUDITED_PASS (both PASS_WITH_FOLLOWUPS,
no blocking finding; the first pass's S2 finding was fixed and re-reviewed).

## Change (5f8344af + bd38d7c1, merge 33eb0260)
- `design_workbench.py`: `add_label_zone` = `prepare_label_zone` (slow, changes nothing) +
  `commit_label_zone` (revision and variant checks, append, `changed`).
- `labels_view.py`: `_background(doing, work, done)` runs the CAD work on a daemon thread and
  finishes on the UI thread through `_work_done`; `_busy` token; while busy Suggest, Add,
  Open Design Model, Use project Design Model and Re-apply labels are disabled; `_same_model`
  refuses a result when the session or (Add) the label list object was replaced meanwhile.
- Measured before (owner's bottle Design Model, in memory): open 2.0 s, suggest 1.4-4.2 s,
  add 2.5-3.0 s on the UI thread; on a worker the main thread stalls <= 70 ms (suggest/add).

## Evidence
- tests/studio 590 passed / 3 skipped; new file 6 tests, 3 consecutive runs clean; ruff, mypy clean.
- CI "Locked Python quality" + signing-material scan passed on bd38d7c1 before merge.
- Concurrency probe (synthetic jar): 3 threads x 12 open+suggest+add runs, no error, all
  results equal the single-thread reference. Not a proof of kernel thread safety.
- Real app (OwnerDev 33eb0260, owner project, Assembled): Suggest zone - buttons greyed, window
  repainted 1 s after the press, then variant "wrap" filled; Add label zone - same, then
  "Added wrap label: 152.3 x 69.0 mm_unverified. Saved in the project". This test added one
  wrap label zone (no artwork) to the owner's project.

## Reviewer follow-ups (not done)
- The part selector, project change, Edit > Undo/Redo and other pages can still replace the
  model while a step runs: the result is refused, but CAD work may then run on two threads.
- `refresh()` after clearing `_busy` is not in try/finally; variant field is cleared even if
  edited meanwhile; BaseException path, kind change while busy and close-while-busy untested.
- Still on the UI thread: opening a Design Model and restoring saved labels (about 2 s plus
  about 3 s per saved label), Scan Master promotion, first Measure load.
