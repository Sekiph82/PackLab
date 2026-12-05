# CLAUDE_PEER_REVIEW - Measure & Design closure hint (V01)

Reviewer: independent Claude source reviewer (not the builder; no CHATGPT_AUDIT / CODEX_PEER_REVIEW).
Branch `fix/measure-hint-labels`, head `4ffcda1f21c5ef3c14968f4f20c34a40b4c0fea8`, base `origin/main` `f7ff042b863696cf6c2ca2ba828a71437fe669ce`.
Files: `apps/windows-studio/src/packlab_studio/measure_view.py`, `apps/windows-studio/src/packlab_studio/i18n.py`, `tests/studio/test_closure_thread_view.py`.

## Verdict: CHANGES_REQUIRED

The bug is real: the old hint said "No Design Model yet" while the project did have one. The refactor itself is fine. The problem is the new text. It tells the owner to press 4. Fit Design Model to "edit it or add a neck finish", and Fit does not do that. For a standalone model it does nothing, and for a fitted model it builds a different one.

## Findings

1. HIGH - The hint is false for a standalone Design Model (one made on Package Families, with no Scan Master). `measure_view.py:528-531`.
   With nothing loaded and no Scan Master, `fit_design` goes to `_scan_master_for_fit` (`measure_view.py:1216-1221`) and refuses. The hint sends the owner to a button that cannot do what the hint says.
   Repro (temporary test in the worktree, since deleted): new project, `pf.create_standalone("tube", ...)`, `persist_design_model_revision`, then `view.fit_design()`. Observed:
   - hint: `The saved Design Model is not open here: fit it (4. Fit Design Model) to edit it or add a neck finish.`
   - status: `Fit Design Model failed: nothing to fit yet. Open the built model ... press 1. Isolate object and 2. Scale ...`
   - `view.design` stayed `None`.
   If a Scan Master is selected as well, Fit fits that Scan Master and saves the result as the new current Design Model. That replaces the standalone model instead of opening it.

2. HIGH - For a Design Model fitted to a Scan Master, "fit it ... to edit it" is misleading. `measure_view.py:528-531`.
   This is from reading the code; I did not reproduce it with a Scan Master fixture. Fit does not load the saved revision. It runs `md.fit_design_automatically(selected Scan Master)` (`:1262`/`:1285`), and `_fitted` then calls `_save()` (`:1345`). `_save` saves a new revision and makes it the project's current Design Model (`:1430-1434`). `_design_is_current` cannot short-circuit this, because `self.design is None` and `_saved` is reset when the project changes (`:348`). Dimension edits or a neck finish saved in the earlier revision are not carried over, so they disappear from the current model; the old revision remains only as history. Telling the owner to "fit it to edit it" invites exactly this loss. The view has no "open saved Design Model" path (`restore_draft` only re-fits from a draft). Labels > Use project Design Model is a different view.
   Fix: say what is true. For example: "The project's saved Design Model is not open in this editor. 4. Fit Design Model makes a new automatic fit from the Scan Master (it does not open the saved one or keep its edits)." For a standalone record (`scan_master_revision_id` empty), point to Package Families, or just state that it cannot be opened here.

3. MEDIUM - "add a neck finish" is also false for non-round saved models. `measure_view.py:529-530`.
   `closure_button` is enabled only for `md.DesignState` (`:526`). A saved oval or rounded-rectangle model, or a standalone tube (`pf.FamilyDesign`), can never get a neck finish here. The hint should depend on the saved record's kind, or leave that clause out.

4. LOW - When the Design Model cannot be read, the hint says "No Design Model yet". `measure_view.py:367-375`.
   The flag becomes False when `selected_design_model()` raises. The status line correctly says "Project Design Model unreadable: ...", but the hint underneath says "No Design Model yet: fit one first". Observed in the probe: `UNREADABLE TEXT: Project Design Model unreadable: boom | HINT: No Design Model yet ...`. This matches the old behaviour, so it is not a regression, but the two lines contradict each other.

5. LOW - Turkish wording. `i18n.py:205-211`.
   - "...düzenlemek veya boyun bitişi eklemek için oturtun (4. Tasarım Modelini oturt)." "oturtun" has no object here; "yeniden oturtun" or "modeli oturtun" reads better. The text has to be rewritten for findings 1-3 anyway.
   - "Derinlik (kısa kenar, yalnızca yuvarlak olmayanlar)" should be "Derinlik (kısa kenar; yalnızca yuvarlak olmayanlar için)". Without "için" it reads as "only the non-round ones" rather than "for non-round only".
   - "Çap / genişlik (uzun kenar)" reads naturally.

## Checked with no defect found

- Order of setup: `_project_design_saved` is set in `__init__` (`:144`) before the first `_sync_buttons()` (`:327`) and before the listener is registered (`:328-330`). No AttributeError path.
- Flag going stale: it is recomputed on every `refresh_project_design`, which the manager listener calls on each metadata change (persist, undo/redo, open/new/close). Project switch to an empty project gives "No Design Model yet" (probe `SWITCH HINT`). Closing the project gives "No Design Model yet" (test). When the flag changes, `_sync_buttons` runs again after the update, so the hint cannot lag behind the scan-master branch's earlier `_sync_buttons` call. Mutation M2 confirms this.
- Refactor behaviour: `selected_design_model()` is still not called when there is no project. The "unreadable", "no project open" and "none saved yet" texts are the same as before. The only new effect is one extra `_sync_buttons()` when the flag changes, which is idempotent.
- When `self.design` is not None, the new branch is never reached, so the fitted/round/lofted hints are unchanged.

## Tests run (by this reviewer)

Environment: `.venv` Python, `QT_QPA_PLATFORM=offscreen`, PYTHONPATH as instructed.
- `tests/studio/test_closure_thread_view.py`: 9 passed.
- Broader related files (11 files: `conftest.py`, `test_closure_thread_view.py`, `test_labels_per_part.py`, `test_library_compare_lineup.py`, `test_measure_design.py`, `test_pack_sustainability_view.py`, `test_project_parts.py`, `test_shipping_case_view.py`, `test_sleeve_view.py`, `test_step_design_reference.py`, `test_viewer_state_persist.py`): 117 passed, 1 warning, 191 s.
- Mutations, each restored with `git checkout --`, tree clean afterwards. All 5 were killed (1 failed / 8 passed each time):
  - M1: disable the new branch (`if False and ...`).
  - M2: drop the `_sync_buttons()` after the flag changes.
  - M3: make the flag sticky (`old or new`), so it never resets.
  - M4: delete the Turkish entry for the new hint.
  - M5: delete the Turkish entry for "Diameter / width (long side)".

Test-quality note: the new test checks the hint text and the tooltip, the reset when the project closes, and the Turkish labels. It does not check that the hint's advice can be followed. A test that presses Fit after the hint appears for a standalone model would have caught finding 1. The fix should add one.

---

## R1 - commit `021aeaf8b2fc2bb2e1bb626581145fc6fc19d658`

### R1 verdict: PASS_WITH_FIXES (only low findings; R1-1 should be fixed before acceptance)

The V01 findings are resolved:
- F1 is fixed: a standalone model now gets its own hint pointing to Package Families.
- F2 is fixed: the fitted hint says Fit makes a new fit and that edits are not carried over.
- F3 is fixed: the neck-finish claim is gone.
- F4 is fixed: there is a separate hint when the saved model cannot be read.
- F5 is fixed: the Turkish wording is corrected.

### Texts checked against the code

- **Fitted hint**: "makes a new automatic fit from the Scan Master and saves it as a new revision; edits of the saved one are not carried over". True in the normal case.
  - `fit_design` calls `md.fit_design_automatically(scan_master)` (`measure_view.py`, fit_design), then `_fitted`, then `_save()`, which calls `persist_design_model_revision`.
  - That function writes a new record and sets it as `active_design_model_revision_id` (`project.py:717-757`). Records are append-only: the same id is refused at `:718-721`.
  - The revision id is a hash that includes `created_at_utc` (`core/src/packlab_core/design_model.py:436`). `created_at_utc` is `_now()` at one-second resolution (`measure_design.py:156-157, :1657`). A new fit therefore always gets a new id, different from the saved one.
  - `_design_is_current` cannot skip the fit, because `self.design is None` in every state where this hint is shown.
  - Nothing from the saved document is read during the fit, so edits are not carried over.
- **Standalone hint**: true. Package Families has "Open the project's current Design Model" (`package_families_view.py:117`, `open_current` at `:596`), and it loads `package_family_workflow` documents.
  - The kind is read from the record's `scan_master_revision_id`. `persist_design_model_revision` stores `None` for standalone records (parent with no Scan Master, `project.py:672`) and the real id for fitted ones, so the classification matches the stored record.
- **Unreadable hint**: true. The "see above" refers to `project_design`, which is the first row of the Design form (`design_form.addRow(self.project_design)`). The closure hint comes later in that form.
- **Turkish**: reads naturally and follows the existing convention ("Scan Master'dan", "Ambalaj Aileleri" = Package Families at `i18n.py:113`). "Derinlik (kısa kenar; yalnızca yuvarlak olmayanlar için)" is now correct.

### Findings (R1)

R1-1. **LOW** - The three new hint texts have no test for their Turkish entries. File: `tests/studio/test_closure_thread_view.py` (the new test and `test_turkish_strings_exist_for_the_section`).
- Repro: delete the Turkish entry for "...edit it on Package Families." (M5) or for "...cannot be read (see above)." (M6) in `i18n.py`. `test_closure_thread_view.py` still gives 9 passed.
- With both entries deleted, 5 other Turkish-using studio files also pass (43 passed).
- An English hint would then appear in the Turkish UI with no test failing.
- Fix: add the three new keys to the key tuple in `test_turkish_strings_exist_for_the_section`.

R1-2. **LOW** - The fitted hint over-promises in some cases. File: `measure_view.py` `_sync_buttons`, fitted branch. Found by reading the code; not reproduced.
- If no Scan Master is selected any more (for example Edit > Undo of the promotion), Fit refuses with "nothing to fit yet".
- If a model is loaded on screen, Fit first promotes that model to a new Scan Master and then fits it.
- If the project refuses the write, the fit is "NOT saved automatically".
- Fit shows the real reason in each case, so the owner is not misled for long.
- Optional: "...makes a new automatic fit (from the selected Scan Master or the measured model on screen)...".

R1-3. **INFO** - The standalone hint could name the button on that page: "Open the project's current Design Model". Also, if a Scan Master is selected as well, pressing Fit here replaces the standalone model as the current one. The hint does not mention this, but it does not claim otherwise.

### Checked with no defect

- The `kind` value is recomputed on every refresh. `_sync_buttons` runs again whenever it changes.
- No project gives `None`, so the hint says "No Design Model yet" after the project is closed.
- The project-switch behaviour of V01 is unchanged.
- The `project_design` status texts are the same as before.

### Tests run (R1, by this reviewer)

- `test_closure_thread_view.py` + `test_measure_design.py` + `test_step_design_reference.py` + `test_project_parts.py` + `test_labels_per_part.py`, clean tree: 68 passed, 160 s.
- Mutations (each restored with `git checkout --`, tree clean afterwards):

| Mutant | Change | Result |
|---|---|---|
| M1 | swap "fitted" and "standalone" | killed |
| M2 | treat unreadable as None | killed |
| M3 | drop the `_sync_buttons()` after `kind` changes | killed |
| M4 | make `kind` sticky (`old or new`) | killed |
| M5 | delete the standalone Turkish entry | survived (R1-1) |
| M6 | delete the unreadable Turkish entry | survived (R1-1) |

- The new test exercises the real path for the standalone case: it presses Fit with `background_fit=False` and checks that `design` stays `None` and the hint is unchanged.
- The fitted and unreadable cases are tested by patching `selected_design_model`. That is acceptable for the hint logic, but no test runs a real Fit on top of a saved fitted model.
