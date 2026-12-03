# CLAUDE_PEER_REVIEW - PR #88 fix/ui-idle-jobs-band - V01

Reviewer: independent Claude peer reviewer (not builder/tester). Head c5449adc, diff origin/main...HEAD (1 commit, 4 files).

## Verdict: CHANGES_REQUIRED

The startup half (shell.py:1005-1006) is correct. The flag in update_jobs_dock (workspace.py:100-109) goes stale in three paths I reproduced. In each, a Jobs dock the owner opened gets hidden when the job ends, which breaks the PR's own claim that "a dock the owner opened from View stays open".

## Tests run (offscreen, PYTHONPATH core/src;apps/windows-studio/src;server/src)
- test_viewer_state_persist.py, test_studio_visual_polish.py, test_workspace.py, test_jobs.py, test_shell.py: 26 passed.
- My probe (scratchpad/probe/test_probe_jobs_flag.py, not in repo): 3 of 3 FAILED, one failure per finding below.

## Findings

### M1 (Medium): Parts-screen round trip hides the owner's Jobs dock
Steps: the owner has Jobs open from View. They open the parts screen (shell.py:834-838 saves JOBS=True and hides every dock). A background job starts there. update_jobs_dock sees the dock hidden, calls show() and sets the flag (workspace.py:100-102). Back (shell.py:852-856) restores JOBS=True and calls update_jobs_dock. The dock is visible, so the flag stays True. When the job ends, workspace.py:107-109 hides the owner's dock.
Probe result: flag False, visible False after succeed.
This path matters in practice because the V02 note A work keeps background imports and builds running while the parts screen is open.

### M2 (Medium): Closing and reopening from View during a job is not respected
A job auto-shows the dock (flag True). The owner closes it, then reopens it from View while the job still runs. Nothing clears the flag, so the job end hides the dock again. The owner's View action is never seen by the flag.

### L1 (Low): isVisible() gives the wrong answer while the main window is unshown
workspace.py:100 uses dock.isVisible(), which is False for every dock before the window is shown, even when the dock is not hidden. A job that starts before window.show() marks an owner-restored dock as auto-shown, and the job end then hides it. In the app this is rare (restore runs in __init__, shell.py:345, and jobs normally start later), but isHidden() / isVisibleTo(window) is the correct test.

### Checked, no defect
- Signal ordering: job_added then history_changed (jobs.py:81-82), and job_changed then history_changed (jobs.py:189-190). The first idle call hides the dock and clears the flag; the second does nothing. The flag cannot flip on a QUEUED job because active_jobs counts every non-terminal job (jobs.py:96-97).
- Closing the dock while a job runs: the next job_changed shows it again (same unconditional re-show as before this PR, not a regression). On idle the flag is cleared and hide() on a hidden dock does nothing.
- closeEvent (shell.py:1231-1243): with jobs active, close is deferred until shutdown; cancellations reach the idle branch, so saveState records the auto-shown dock as hidden. The startup hide at shell.py:1005-1006 covers any other saved-visible idle Jobs dock anyway.
- Side effect to note: a Jobs dock opened from View never survives a restart, because the startup hide is unconditional. This matches the owner's complaint and is acceptable, but the PR text should say so.
- Pre-existing, not from this PR: closing the window while the parts screen is open saves every dock as hidden (saveState at shell.py:1243 runs while open_parts_screen's hides are in effect), so Properties/Logs choices are lost on the next start.

## Tests
- The new assertions (test_studio_visual_polish.py:123, test_viewer_state_persist.py:303/312) are real, not tautological, but they only cover the plain auto-show/auto-hide path and the startup path. No test covers M1, M2 or L1.

## Suggested minimal fix (for the builder)
- workspace.py:100: use `dock.isHidden()` instead of `not dock.isVisible()`.
- Clear the flag on an owner toggle: `dock.toggleViewAction().triggered.connect(lambda *_: setattr(self, "_jobs_shown_for_a_job", False))`. This fixes M2.
- shell.py:852-856: if the saved JOBS visibility was True, clear the flag after restoring, since the owner had it open. Or save and restore the flag together with _docks_before_parts. This fixes M1.
- Add one regression test per path: the M1 parts-screen round trip and the M2 View reopen.
