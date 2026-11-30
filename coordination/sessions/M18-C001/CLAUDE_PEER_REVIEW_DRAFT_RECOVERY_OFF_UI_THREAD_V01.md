# Measure: recovering an autosaved draft off the UI thread; recovery kept until saved (PR #71) - peer review V01

Date: 2026-11-30. Implementer: Claude Code main session. Reviewer: packlab-reviewer subagent
(separate, read-only; four passes on 0dab2ff2, 9805ab5a, 1ae050ed, 447bf823). Status:
CLAUDE_PEER_AUDITED_PASS (all PASS_WITH_FOLLOWUPS; each pass's medium finding fixed and
re-reviewed in the next).

## Change (merge 2d4b5cbe)
- `measure_view.restore_draft`: the draft is validated on the UI thread; the re-fit
  (`md.fit_design_automatically`, 8-14 s on a real bottle) runs through `_background`; the
  edited design is adopted on the UI thread; refused if the Scan Master changed. `busy` property.
- `shell.accept_recovery`: the autosave draft is checkpointed again right after accepting, so the
  recovery item stays until the restored design is saved (save discards it, edits re-autosave
  it): a failed re-fit or a crash during it no longer loses the draft (pre-existing defect: the
  item was removed before the restore). A page busy with another step restores the draft as
  soon as it is free (200 ms poll), only while the draft is still offered and no design is on
  the page; stops if another project is opened.

## Evidence
- tests/studio 619 passed / 3 skipped on 447bf823; recovery test (fail / busy-then-restored /
  existing design kept / restored-then-saved) 3 consecutive runs clean; ruff, mypy clean; CI green
  (Locked Python quality 26m06s, signing scan) before merge.
- Reviewer pass 1 found the item removed before the restore (MEDIUM); pass 2 found the busy-page
  message pointing to a project reopen that clears checkpoints (MEDIUM); pass 3 found a delayed
  restore could lay a stale draft over newer work (MEDIUM); all fixed. Pass 4: no medium finding.

## Not done / limits
- NOT verified in the real app window: another Claude session held the computer-use lock when
  this was merged; forcing a crash-and-recover on the owner's project was also not attempted.
- LOW follow-ups: `recovery.inspect()` inside the QTimer callback is not guarded against
  OSError/ValueError (PySide logs, does not abort); when the delayed restore is skipped the status
  still says it is waiting; no test for the discard/save-supersede path of the guard; a clean
  close clears the checkpoint as for any unsaved autosaved edit.
