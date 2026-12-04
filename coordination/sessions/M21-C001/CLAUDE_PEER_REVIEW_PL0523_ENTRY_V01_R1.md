# CLAUDE_PEER_REVIEW PL-0523 Studio entry V01-R1 (fix verification)
PR #127, branch feat/pl-0523-studio-entry, head 0eaa3ef9955f8a129a6aa3c5c91e9458c8bde190. Fixes are in 0eaa3ef9, on top of the V01 record 0249e53f. Reviewer: independent Claude reviewer (not the author). The findings below are the reviewer's own.
Verdict: PASS. E-M1, E-M2, E-L1, E-L3 and E-I1 are resolved, and the rejection of E-I2 is accepted. Two LOW advisories remain open. Real render digests are still NOT_VERIFIED (the builder's own). The task stays [ ] until the coordinator's acceptance step.

## Evidence (reviewer-run, Windows, venv Python, offscreen, detached worktree at the head)
- I reviewed the diff 0249e53f..0eaa3ef9: batch_render_dialog.py (+2 kill-if-cancelled, +Jobs progress), design_workbench.py MockupJob._runner (+2), tests/studio/test_batch_render_dialog.py (+3 tests and 2 stronger asserts), and the evidence file.
- pytest on the focused set (batch dialog, core batch/render, visual polish including the 1280x720 en/tr overflow test, and the Labels tests): 91 passed, 3 skipped. The batch dialog file on its own gave 9 passed, three times in a row.
- ruff check core apps server tools tests: pass. mypy --no-incremental core apps server tools: 356 files clean.
- Child-process leak check: I listed processes whose argv ends in `import time; time.sleep(60)` before and after each normal run. The list was empty every time, so the normal test run leaves no sleeper behind. After the mutation runs the list was empty too, because the sleepers had expired.
- Mutations against tests/studio/test_batch_render_dialog.py (all restored; git clean):

  | Mutation | Result | Failing tests |
  |---|---|---|
  | cancel() does not kill | KILLED | 2 (sleeping child, close mid-run) |
  | reject() does not cancel | KILLED | 1 (close mid-run) |
  | runner ignores cancel after exit | KILLED | 3 |
  | batch button not added to render_form | KILLED | 1 (reachability test) |
  | new race kill removed (pre-fix code) | KILLED | 1 (cancel before the handle is stored), which ran for the full 10 s timeout |
  | Jobs update_progress removed | KILLED | 1 |

- Race test check: the patched Popen launches the real child and then calls cancel() before it returns, which is exactly the window between launch and storing the handle. It fails on the pre-fix code and passes on the head.
- GUI thread: a spy on JobManager.update_progress during a full mocked batch saw every call on the main thread. `_show_progress` is the slot of the class Signal `_progress`, which the worker emits; the call is queued and never made from the worker. A late progress signal after `_done` is ignored, because `_job_id` is then None, and the index only rises, so update_progress never sees backward progress.
- E-I2: I accept the rejection. Turkish "(Blender)" was dropped to stay within the 1280x720 fit, and the overflow test passes.

## Open LOW advisories (not blocking)
- R1-L1 design_workbench.py:610-611. The same race fix in MockupJob._runner has no test: removing it left the Labels and batch tests passing (35 passed, 1 skipped). A twin of the batch race test for MockupJob would guard it.
- R1-L2 The evidence file now states honestly that Cancel was not run against real Blender by the builder. The reviewer's V01 real Blender 5.2.2 kill probe (launch and cancel through `_runner`, no orphan) is the only real-Blender cancel evidence, and it predates this fix.

## Limits
- No full Blender render was run, and the visual look was not inspected (no visible screen).
- No GitHub Actions run was inspected for this head.
