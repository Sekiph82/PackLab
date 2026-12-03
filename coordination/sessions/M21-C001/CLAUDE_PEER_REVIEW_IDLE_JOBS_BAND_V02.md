# CLAUDE_PEER_REVIEW - PR #88 fix/ui-idle-jobs-band - V02

Reviewer: independent Claude peer reviewer (not builder/tester). Head a30c1183 (fix on top of c5449adc). Reviewed: git show a30c1183, plus the full origin/main...HEAD flow in workspace.py and shell.py.

## Verdict: PASS

## V01 findings
- M1 FIXED: after the saved dock states are restored, close_parts_screen calls keep_jobs_dock() when Jobs was saved as open (shell.py:852-858). The flag is cleared before update_jobs_dock runs, so the job's end no longer hides the owner's dock. My scratchpad probe still fails for M1, as expected, because it mimics Back by hand and never calls close_parts_screen. The real-window test test_back_keeps_a_jobs_dock_the_owner_had_open covers the actual Back path through parts_back_button.
- M2 FIXED: the Jobs toggleViewAction().triggered signal now calls keep_jobs_dock() (workspace.py:46-49, 115-117). My probe test_owner_reopens_from_view_during_job now passes.
- L1 FIXED: the check is now dock.isHidden() (workspace.py:104). My probe test_unshown_window_marks_owner_dock_as_auto now passes.

## Tests (offscreen, the five requested files)
- test_viewer_state_persist.py, test_studio_visual_polish.py, test_workspace.py, test_jobs.py, test_shell.py: 29 passed (26 before, plus 3 new).
- Mutation check: I reverted each fix in a scratch copy of the source, with pytest's ini pythonpath overridden so the copy is loaded. Each mutant fails exactly the new test written for it:
  - keep_jobs_dock() call in shell.py removed: test_back_keeps_a_jobs_dock_the_owner_had_open FAILED.
  - toggle hook made a no-op: test_jobs_reopened_from_view_during_a_job_stays_after_it FAILED.
  - isHidden() changed back to `not isVisible()`: test_jobs_opened_before_the_window_shows_is_the_owners FAILED.
  - Unmutated copy: 5/5 passed.
  So the new tests are not tautological, and the parts-screen test really opens the parts screen (open_parts_screen does not return early).

## Checked for new defects: none found
- Unchecking Jobs in View also fires triggered, which clears the flag while the dock is hidden. The next job signal sees isHidden(), shows the dock and sets the flag again. This is the same auto-show behaviour as before.
- Closing the dock with its X button does not fire triggered, so the flag stays set and the job's next signal shows the dock again. This is unchanged from V01 and not a regression.
- Back when Jobs was saved as closed and a job is still running: the flag is not cleared, and update_jobs_dock shows the dock and sets the flag. When the job ends, the dock is hidden. Correct.
- Signal ordering (job_added/job_changed, then history_changed) and closeEvent behaviour are unchanged from my V01 analysis. The startup hide (shell.py:1005-1006) does not touch the flag.

## Remaining notes (not blocking)
- A Jobs dock opened from View is still hidden on the next start when no job runs, because the startup hide is unconditional. This is intended for the owner's complaint; the PR text should say so.
- Not from this PR: closing the window while the parts screen is open saves every dock as hidden (shell.py saveState in closeEvent).
- The fix commit adds coordination/sessions/M21-C001/CLAUDE_PEER_REVIEW_IDLE_JOBS_BAND_V01.md. That file preserves my V01 review text verbatim, labelled as CLAUDE_PEER_REVIEW. That is fine.
