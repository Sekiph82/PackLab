# Measure: Promote Scan Master off the UI thread; verified Scan Master kept in memory (PR #70) - peer review V01

Date: 2026-11-30. Implementer: Claude Code main session. Reviewer: packlab-reviewer subagent
(separate, read-only). Status: CLAUDE_PEER_AUDITED_PASS (PASS_WITH_FOLLOWUPS, no blocker).

## Measured before (owner's 46,559-triangle part surface, throw-away project under
.local-data with redirected settings, deleted afterwards; timings only, no measurement claim)
Promote 2.0 s on the UI thread: about half building the request (surface read, object
clean-up), half persisting and three listeners each re-loading and re-validating the same
Scan Master. Apply dimensions 0.4 s, Measure 0.04 s (left on the UI thread).

## Change (6ca7db51 + f497ff05, merge b513f1cf)
- `measure_view.py`: `_promotion_work` (no widgets, mutates nothing) runs through the
  existing `_background`; `_commit_promotion` persists on the UI thread; a result prepared for
  another measurement is refused. `promotion_request()` and Fit's `_promote()` share them.
- `project.py`: `_verified_scan_masters` (2 entries) keyed by project id, revision id, the
  SHA-256 of both files' bytes and the record's geometry digest. Every load still reads both
  files and checks their digests against the record and re-checks the authority fields; only
  re-parsing identical bytes is skipped. Seeded by `persist_scan_master_revision`.
- After: 0.4 s on the UI thread, about 1.0 s on the worker (same part surface).

## Evidence
- Reviewer enumerated every check of the old loader: each is either still run on a hit or is
  a pure function of the bytes/record value in the key; frozen revision, manifest and mesh
  cannot be mutated by a caller; project switch without clearing the memory is safe.
- Tests: 5 in tests/studio/test_promote_off_ui_thread.py (worker path, stale measurement,
  worker failure, memory identity, and tamper: same-size byte flips in mesh.json and
  manifest.json plus 7 edited authority-record fields all refused for a loaded revision);
  3 consecutive runs clean; tests/studio 616 passed / 3 skipped; ruff, mypy clean; CI green
  on f497ff05 before merge.
- Real app (OwnerDev b513f1cf, owner project, Assembled): right after the click the window
  showed "Promote: preparing the Scan Master... the window stays usable" with the steps
  greyed; then "Scan Master ... selected; 47,376 triangles; DEFERRED_OWNER_VALIDATION".
  This added one Scan Master revision to the owner's project.

## Follow-ups (not done)
- `_commit_promotion` uses the project revision at commit time: a same-project edit between
  press and commit is not reported as a conflict (reviewer: low, probably benign).
- The memory is not cleared on project close (up to two meshes stay in RAM).
- No test of the shell request provider or Fit's auto-promote while a step runs.
- Still on the UI thread: Apply dimensions (0.4 s), draft recovery at start-up (runs a fit).
