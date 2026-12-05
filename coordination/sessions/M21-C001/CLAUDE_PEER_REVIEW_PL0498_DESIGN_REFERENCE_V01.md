# CLAUDE_PEER_REVIEW PL-0498 Design Model STEP reference V01

- Reviewer: independent Claude reviewer subagent (did not write this code)
- Scope: commit 3873c98c on feat/pl-0498-step-design-reference, `git diff origin/main..HEAD` (base 14739809)
- Files: apps/windows-studio/src/packlab_studio/{i18n.py,measure_view.py,project.py}, tests/studio/test_step_design_reference.py
- Verdict: **CHANGES_REQUIRED** (one functional defect, F1; the rest is low)

## Evidence I ran myself

- `pytest tests/studio/test_step_design_reference.py`: 4 passed (8.5 s, local venv, OCP present). With tests/studio/test_measure_design.py: 46 passed (no regression in the Measure & Design page).
- Repro script for F1 (below): the button is disabled after any background step and stays disabled.
- Mutation checks on project.py / measure_view.py (each restored with git checkout; tree left clean):
  - killed (a test fails): mold_use_authorized, manufacturing_authorized, measured_by_packlab and authority_class checks, the stale-Design-Model check, the sha check in store_step_file, the replace-same-file rule.
  - survived (all 4 tests still pass): `contract` check, `scale_state` check, the "copy exists" check (`is_file`), the `active is None` check in record_step_reference, the Design Model filter on the "STEP reference:" line. The `artifact_path ==` check and the `_STEP_FILE` regex each survive alone because they overlap; removing both is not tested separately (fine as defence in depth).

## Findings

1. **MEDIUM (functional): the "Attach STEP reference…" button is never re-enabled after a background step.**
   measure_view.py:534-547 adds `self.step_button` to the list disabled while `_fit_job`/`_step` runs, but nothing in `_sync_buttons` (measure_view.py:495-547) ever calls `self.step_button.setEnabled(True)`; every other button in that list is re-enabled at the top of the function. Since `attach_step_reference` itself goes through `_background`, in the real app the button works once and is then dead for the rest of the session (also after any Fit / scale / isolate step). The tests do not see it because `_view()` sets `background = False` (test_step_design_reference.py:53).
   Repro (offscreen): build a view with `_project/_view` from the test, then
   `v._step = (object(), "x", None, "", None); v._sync_buttons(); v._step = None; v._sync_buttons(); v.step_button.isEnabled()` -> False (initial True, during step False, after step False).
   Fix: e.g. `self.step_button.setEnabled(True)` before the `if fitting:` block (or base it on project open), and add a test that runs a background step (or the `_sync_buttons` sequence above) and asserts the button is enabled again.

2. **LOW (race, orphan file): project switch while the worker runs.** `store_step_file` (project.py:952-971) uses `self.layout` at the time the worker reaches it, not the project the owner picked the file for. If another project is opened between the click and the copy, the STEP file is copied into the other project's `derived/step_references/`. The record itself is safe: `_step_finished` (measure_view.py:608) discards the result when the project id changed, and `record_step_reference` would refuse a foreign design_model_revision_id anyway. Result: an unreferenced, content-addressed file in the wrong project, no authority damage. Also `store_step_file` reads `self.layout` twice (None check at :954, use at :963): a close in between gives an AttributeError, which `_background` reports as "failed" - harmless. Fix (optional): capture `layout = manager.layout` on the UI thread and pass it/compare project_id in the worker.

3. **LOW: an existing copy is trusted without a digest check.** store_step_file skips the write when the target already exists (project.py:964) and record_step_reference only checks `is_file()` (project.py:1004). A truncated or altered file at `derived/step_references/<sha>.step` is never detected (there is no read-back path that verifies it, unlike `read_label_artwork`). Fix: compare the sha of the existing file before skipping, or verify in record_step_reference.

4. **LOW (test gaps): survived mutations above.** No test for a record with the wrong `contract` or `scale_state`, a missing copy file, `record_step_reference` with no active Design Model (only the UI path is tested), or the Design Model filter on the display line (only one Design Model exists in the tests; a reference must disappear from the line after a new Design Model revision is saved). Add these to test_record_refuses_authority_claims_and_a_stale_design_model plus one display test.

5. **LOW (validation): the stored record is otherwise free-form.** record_step_reference checks the authority flags and path but not `file_name` (str), `size_mm` (3 finite numbers) or `byte_size`. `refresh_project_design` (measure_view.py:384-391) calls `float(value)` on `size_mm` outside its try block, so one malformed record in authority.json (hand edit / future writer) raises out of the page refresh instead of showing "unreadable". Fix: validate the three fields in record_step_reference and guard the display.

6. **LOW (i18n): only the button and the "reading" text are translated.** The file dialog title (measure_view.py:247), the status texts in attach_step_reference ("open a project first", "save a Design Model revision first", the success text) and the "STEP reference: ... not measured by PackLab; no mould or manufacturing use" line are English-only. This matches the surrounding Design Model line, which is also English, so it is consistent with existing practice; note it, not blocking.

7. **INFO: authority labels are correct.** The record keeps EXTERNAL_CAD_REFERENCE, DECLARED_BY_EXTERNAL_CAD, measured_by_packlab/mold_use_authorized/manufacturing_authorized False, and record_step_reference refuses any other value (tested). Display and status say "as declared by the file (not measured by PackLab; no mould or manufacturing use)". No mesh is stored in authority (only counts). Not a Scan Master, not a Design Model change, no undo pointer touched (undo history is per selection pointer, project.py:1238). The earlier bounds follow-up is fixed in core (solids-only bounds, cad_step_import.py:129-135), so size_mm is not inflated by loose geometry.

8. **INFO: thread safety otherwise fine.** The worker only reads the source and writes a new file with the existing create-only `_write_new_bytes` (temp + os.link, FileExistsError handled for a parallel identical copy); all authority writes (`commit_edit`) run in `done` on the UI thread with `expected_revision`, and the stale Design Model check catches a Design Model change during the import. The source is re-read and re-hashed against the parsed bytes (TOCTOU between parse and copy is refused, tested). Path: target name is built from a sha that already equals a computed hexdigest, and `ProjectLayout.path` refuses traversal/links. Memory: up to 2 x 200 MB in memory for the largest allowed file plus an unused mesh; acceptable for now.

## Can PL-0498 be checked off?

Not yet. After F1 is fixed (with a test that would have caught it), the code side of "STEP import into a Design Model reference" is delivered, and the interop part is recorded (PR #92, docs/ecosystem/PL-0498_NIST_STEP_INTEROP.md). It should then still wait for the real-app check (attach a STEP file twice in the running app on the owner PC, reopen the project, see the line under the Design Model) before `[x]`. F2-F6 can be follow-ups.

---

## R1 (re-review of ccf4920f on top of 3873c98c)

- Scope: `git diff 3873c98c..ccf4920f` (measure_view.py one line, project.py store/record, two new tests).
- Verdict: **PASS_WITH_FIXES**: F1 is fixed and tested. What is left is low and can be a follow-up.

Evidence I ran myself:
- `tests/studio/test_step_design_reference.py`: 6 passed. With `tests/studio/test_measure_design.py`: 35 passed.
- Mutations (each restored; tree left clean). Each one makes a test fail: F1 re-enable line removed, `contract`, `scale_state`, `file_name`, `len(size) != 3`, the copy size check, the `is_file` check (stat then raises FileNotFoundError, not ProjectError), `active is None`.
  Survived: `math.isfinite` (NaN is already refused by `value >= 0`; no test with inf), `value >= 0` (NaN is refused by isfinite; no test with a negative size), and the `byte_size` type check (no test with a wrong type).

Per finding:
- F1 FIXED. measure_view.py:534 `self.step_button.setEnabled(True)` before the `if fitting:` block. test_step_button_is_usable_again_after_a_background_step fails when the line is removed (my own mutation run confirms the coordinator's).
- F2 ACCEPTED. `layout` is read once (project.py:954). The orphan copy in another project after a switch is left as is: content-addressed and unreferenced, no authority effect.
- F3 PARTLY FIXED (ponytail, accepted). record_step_reference refuses a missing copy or one whose size is not `byte_size` (project.py:1014-1018, tested with a truncated and a deleted copy). Same-size tampering is not caught, which matches the ponytail note. R1-a (LOW): `store_step_file` still skips the write when any file exists at the target (project.py:965). A damaged copy left by a crash therefore blocks every later attach of that file with "missing from the project or damaged", and nothing in the UI can repair it. Fix: in store_step_file, replace (or refuse with a clear reason) an existing target whose size differs from the content.
- F4 MOSTLY FIXED. The new test covers contract, scale_state, size_mm (length, NaN), file_name, a damaged or missing copy, and no active Design Model. R1-b (LOW): there is still no test that the "STEP reference:" line shows only the references of the current Design Model (the measure_view.py:390 filter survives mutation), and no test for inf, a negative size or a wrong byte_size type (the three surviving mutations).
- F5 FIXED for new records. file_name str, byte_size int (bool excluded via `type(...) is int`), size_mm 3 finite numbers >= 0 (bool excluded). The display (measure_view.py:384-391) still does `float()` outside a try block. That only matters for hand-edited authority files now; not blocking.
- F6 left as is (consistent with the surrounding English Design Model line).

PL-0498: once the coordinator accepts R1-a/R1-b as follow-ups or fixes them, the code meets the "Design Model reference" part. It should still stay `[ ]` until the real-app check on the owner PC (attach a STEP file, attach again after another step to confirm F1 in the real window, reopen the project, see the line under the Design Model).

---

## R2 (re-review of 8424a529 on top of ccf4920f)

- Scope: `git diff ccf4920f..8424a529 -- apps tests` (i18n.py entries, tr() in measure_view.py, store_step_file replaces a wrongly sized copy, three new tests).
- Verdict: **PASS**. R1-a and R1-b are fixed and tested. The notes below are LOW/INFO and do not block.

Evidence I ran myself:
- `tests/studio/test_step_design_reference.py`: 9 passed. The seven studio test files that use the Turkish table (closure thread, labels per part, library compare, sustainability, project parts, shipping case, sleeve): 75 passed.
- Mutations (each restored; tree left clean). Each one makes a test fail: removing the R1-a `target.unlink()`, removing the Design Model filter on the "STEP reference:" line (measure_view.py:390), removing tr() from "save a Design Model revision first", removing tr() from the success text.
  Survived: tr() removed from the file dialog title (cannot be seen offscreen; trivial) and from "open a project first" (the path is not tested in Turkish; trivial).

Per item:
- R1-a FIXED. project.py:965-966 deletes an existing copy whose size differs from the bytes that were just hashed, then writes it create-only again. test_a_damaged_copy_is_replaced_on_the_next_attach covers it. The target comes from `ProjectLayout.path` (no links, no traversal), so the unlink cannot leave the project. A locked file on Windows raises OSError, which `_background` shows as "failed"; acceptable.
- R1-b FIXED. test_only_references_of_the_current_design_model_are_listed saves a second Design Model revision and checks that the line no longer lists the file while the record is kept.
- F6 FIXED for the owner-facing status texts and the dialog title. Only the appended "STEP reference: ..." line stays English, next to the Design Model line, which is also English (consistent).

Turkish texts (my reading):
- "STEP referansı ekle(…)", "STEP dosyası okunuyor", "önce bir proje açın": natural.
- "önce bir Design Model revizyonu kaydedin" and "{name} Design Model ile birlikte saklandı": understandable and grammatical. i18n.py already uses both "Tasarım Modeli" (e.g. :206, :341, :364) and "Design Model" (closure strings :231, :234, :243), so this follows the nearest closure strings. LOW/INFO: one term (preferably "Tasarım Modeli", as on the Measure page buttons) would read better. Not in scope here.
- "{size} mm dosyanın bildirdiği ölçü (PackLab ölçmedi)": correct and clear. "(PackLab tarafından ölçülmedi)" would sound a little more formal. Optional.
- LOW: on a refusal the status reads "STEP referansı ekle failed: <reason>". "failed" comes from the existing shared `_run`/`_background` code (English on every Measure step), not from this change.

PL-0498: the code side of "STEP import into a Design Model reference" is now delivered and reviewed, and the interop record is from PR #92 (docs/ecosystem/PL-0498_NIST_STEP_INTEROP.md). From my side the task can be checked off once the real-app check on the owner PC passes: attach a STEP file in Turkish and English, attach again after another step (F1 in the real window), reopen the project, and see the line under the Design Model. The TASKS flip also needs the PL-0517 reconciliation row.
