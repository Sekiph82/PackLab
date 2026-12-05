# CLAUDE_PEER_REVIEW - PL-0493 Apply dimensions off the UI thread (V01)

Reviewer: independent Claude source reviewer (not the builder; not a CHATGPT_AUDIT or CODEX_PEER_REVIEW).
Scope: PR #157, branch `pl0493-apply-off-ui`, head `c7d0820c2f64ea987524163469e130ca60a828ad`,
base `origin/main` `1dcf0d0a73bbc86cff624603f82d380f1624ad6f` (`git diff origin/main...HEAD`).
Files: `apps/windows-studio/src/packlab_studio/measure_view.py`,
`tests/studio/test_measure_steps_off_ui_thread.py`.

## Verdict: PASS_WITH_FINDINGS (no blocking findings)

## Tests run by the reviewer
`QT_QPA_PLATFORM=offscreen .venv python -m pytest -q -p no:cacheprovider tests/studio/test_measure_steps_off_ui_thread.py tests/studio/test_promote_off_ui_thread.py tests/studio/test_measure_design.py`
-> 44 passed in 74.86 s (Windows, offscreen). Basetemp deleted afterwards. No CI run inspected by this reviewer.

## What was checked
- Thread safety of `work`: `_edited` (measure_view.py:65-73) is module-level and touches no widget;
  actor and spinbox values are read on the UI thread before the worker starts (measure_view.py:1379-1380,
  471). `md.edit_dimensions` (measure_design.py:1881-1912) builds new revisions/new `DesignState`,
  does not mutate the input. `pf.edit` (package_families.py:1400-1447) builds new values/models;
  the only shared mutable state is `_POUCH_REVISIONS` (pouch family only, not reachable from
  Measure & Design, whose designs are revolved `DesignState` or oval lofts). OCP BREP work on a
  worker thread already has precedent (fit and restore re-fit ran there before this PR).
- Stale results: `_step_finished` (measure_view.py:647-664) drops results on project/model change;
  `done` additionally refuses when `self.design is not design` (measure_view.py:1386-1390). Restore
  keeps its Scan Master revision check (measure_view.py:480-483).
- Buttons: `_background` sets `_step` and calls `_sync_buttons` (measure_view.py:622-626); with a step
  in flight Apply/Save/Closure/spinboxes/Fit are disabled (measure_view.py:576-594). Test asserts this.
- Autosave/dirty: `_adopt` -> `_mark_dirty` -> `draft_changed` unchanged (measure_view.py:1192-1200,
  346-349); adoption still occurs on the UI thread. Shell recovery waits on `measure.busy`, which now
  also covers an in-flight Apply (shell.py:1158-1172). `draft()` during an in-flight Apply records the
  old base revision plus the new spinbox values; recovery re-fits and re-edits, consistent.
- `background=False` (tests/studio/conftest.py:25): `_background` -> `_run(label, lambda: done(work()))`,
  synchronous, identity guard passes; existing synchronous tests (test_measure_design.py:195, 583, 761)
  pass.
- Other callers: no other callers of `_edited`; `apply_dimensions` is only wired to `apply_button`
  (return value ignored by Qt). `package_families_view.apply_dimensions` is a separate method, untouched.
- Revert sensitivity: on the base revision `apply_dimensions` returns None, so
  `assert view.apply_dimensions()` fails; a synchronous implementation returning True would block in
  `held` on the UI thread and fail `_off_the_ui_thread` / the 60 s gate. Not tautological.

## Findings
1. LOW - tests/studio/test_measure_steps_off_ui_thread.py:216-255: the test does not assert the
   autosave side of the task ("revalidate autosave/recovery integrity"): no check that `view.dirty`
   becomes True / `draft_changed` fires after the background Apply, nor that the stale result leaves
   `dirty` and `draft()` unchanged. Covered indirectly by unchanged `_adopt`, but not pinned.
2. LOW - tests/studio/test_promote_off_ui_thread.py:168-203: restore now runs the dimension edit in the
   worker (measure_view.py:475-477), but the test only gates `fit_design_automatically`; it does not
   assert `edit_dimensions` ran off the UI thread. A regression moving the edit back into `done`
   would still pass.
3. INFO - tests/studio/test_measure_steps_off_ui_thread.py:252: the stale path is simulated by
   assigning `view.design = fitted` directly; no real UI path can change the design mid-step because
   the controls are disabled, so the guard is defensive. Acceptable.
4. INFO - measure_view.py:1388-1390: the stale-result message is English-only, consistent with the
   other status strings in this view (not wrapped in `tr`); no regression versus base.

## Limits
Offscreen Qt only; no real-app run, no timing measurement of the ~0.5 s oval loft claim, no GitHub
Actions artifact inspected by this reviewer.

## R1 (head f061fab8): PASS

Diff `git diff c7d0820c f061fab8` touches tests only (no source change):
- L1 resolved: tests/studio/test_measure_steps_off_ui_thread.py:241-259 now asserts `view.dirty` and a
  `draft_changed` emission whose `draft()["height_mm"]` equals the applied height after the background
  Apply, and that the stale result leaves `dirty` False with no new draft emitted.
- L2 resolved: tests/studio/test_promote_off_ui_thread.py:194-212 records the threads calling
  `md.edit_dimensions` during restore and asserts all are off the main thread.

Reviewer evidence: the two files -> 15 passed in 17.72 s (offscreen). Mutation check in a disposable
detached worktree at f061fab8 (removed afterwards): moving the restore edit back into `done` (UI thread)
makes the restore test fail exactly at `assert edits and all(thread is not threading.main_thread() ...)`
(1 failed). L2 assertion is therefore not tautological. INFO findings 3-4 unchanged, non-blocking.
Final verdict for PL-0493 source/test review: PASS.
