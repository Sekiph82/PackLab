# CLAUDE_PEER_REVIEW PL-0524 Studio entry and STEP/GLB export V01

## Summary

- **Task:** PL-0524, closure thread: Studio entry point and STEP + GLB export (PR #128).
- **Reviewer:** independent Claude Code peer reviewer, not the author. These are my own findings; builder claims are listed separately and were re-checked, not copied.
- **Base:** 99b0ccf9. **Reviewed head:** a62f554994dbb4726aacf94393589199c492f482 (branch `feat/pl-0524-studio-step`).
- **Verdict: CHANGES_REQUIRED** (one Medium test-tautology finding against an explicit acceptance criterion; production code behaves correctly by inspection and by my own probes).
- PL-0524 stays `[ ]`. This review does not edit `TASKS.md`.

## Evidence (reviewer-run, detached worktree at a62f5549)

Run conditions: venv python, `PYTHONPATH=".;core/src;server/src;apps/windows-studio/src"`, `QT_QPA_PLATFORM=offscreen`, `-p no:cacheprovider`, basetemp under `.claude/scratch/pl0524er` (deleted afterwards).

- Focused + regression set, **142 passed**: cad_step_export, closure_thread_export, cad_step_roundtrip, pl0390_step_independent_parse, cad_mesh_export, cad_stl_export, cad_step_import, cad_export_manifest, closure_thread_profile, studio closure_thread_view, measure_design, measure_status_wraps, measure_steps_off_ui_thread, studio_visual_polish (Turkish and English 1280x720 overflow).
- Reordered run (closure export first, then cad_step_export, roundtrip, pl0390 parse): 19 passed.
- Same-process OCCT state: cad_step_export + roundtrip tests (11 passed), then two closure exports, then cad_step_export + roundtrip + pl0390 again (12 passed), all in one interpreter.
- `ruff check core apps server tools tests`: all checks passed.
- `mypy --no-incremental core apps server tools`: no issues in 358 source files.
- Builder's "153 passed" covers a different file set; I did not reproduce that exact count.

### Independent invariants (own script, parsing the written GLB and STEP, not `closure_thread_bodies`)

Fixture: `tests/core/test_closure_thread_profile.FINISH` (T 2.8, E 2.6, I 2.0, H 1.0, S 0.1, pitch 0.3, flank 60, synthetic values) with 1 start / 2 turns, and 2 starts / 1 turn.

- **Radii:** thread vertices r in [1.30000, 1.40000] = [E/2, T/2]; wall r in [I/2, E/2].
- **Axial range:** thread z in [0.24226, 0.95774] = [H - S - turns*lead - half_base, H - S + half_base], half_base = depth*tan(30 deg) = 0.05774. Crest starts at z = 0.9 = H - S.
- **Lead:** fitted from the crest helix in the GLB: 0.300000 (1 start), 0.600000 (2 starts) = pitch*starts.
- **Handedness:** d(theta)/dz > 0 on the crest helix: right-hand, as documented (`RIGHT_HAND_ASSUMED`).
- **Start phasing:** 2-start crests begin at 0 and 180 degrees at the same z, so adjacent ridges are one pitch apart axially.
- **Closed, consistently wound:** every GLB edge of wall and thread bodies occurs once in each direction; signed volumes positive. Seal land is open, as documented.
- **Volumes:** GLB wall 2.166828 = analytic 128-gon annulus; STEP wall 2.167699 = pi*(1.3^2-1.0^2)*1.0 (exact revolve). Thread: axial-section Pappus A*2*pi*r_c*turns = 0.096736; STEP ruled loft 0.096581 (0.9984), GLB 0.096483 (0.9974), consistent with chordal approximation. 2-start: each ridge 0.04829 STEP.
- **STEP:** `BRepCheck_Analyzer` valid; `SI_UNIT(.MILLI.,.METRE.)`; product name `closure-thread-mm-unverified-not-for-mould-use`; 0 NEXT_ASSEMBLY_USAGE_OCCURRENCE; solid count 1 + starts.
- **Determinism:** STEP/GLB/JSON SHA-256 identical across three separate interpreters, including one where cad_step_export tests had already run (s1 STEP dcec45a1..., GLB 1870dfd0..., JSON 72cd3b9b...).
- **OCCT statics:** `write.step.unit`, `write.step.product.name`, `write.step.assembly` = ('MM', 'Open CASCADE STEP translator 7.9', 2) before and after. The statics change, write, reopen and restore all occur inside `_STEP_EXPORT_LOCK` (an RLock shared with cad_step_export).
- **Honesty:** JSON and GLB node extras carry `unit`/`coordinate_unit` `mm_unverified`, `scale_state` `metric-unverified`, `mold_use_authorized: false`, `not_for_mould_use: true`, `tolerance_stack_applied: false`, `physical_accuracy_validation_status: DEFERRED_OWNER_VALIDATION`; GLB node scale 0.001. No validation claim found. Export refuses models that are not mm_unverified/METRIC_UNVERIFIED/mould-unauthorized.
- **Dialog size:** with the cap group open and a six-line outcome, sizeHint 838x609 (en), 862x609 (tr), inside 1280x720.

### Mutation probes (each restored with `git checkout`, tree clean afterwards)

| # | Mutation | Result |
|---|----------|--------|
| 1 | handedness flipped (`- turns*fraction` -> `+`) | killed (4 failed) |
| 2 | start phasing removed (`0 * start / starts`) | killed (1 failed) |
| 3 | `write.step.assembly` not restored | killed (1 failed) |
| 4 | `not_for_mould_use: False` | killed (1 failed) |
| 5 | closure button enabled for any design (incl. lofted `FamilyDesign`) | **survived** (12 passed) |
| 6 | `_closure_attached` sets `self.design` without `_adopt` (no `_mark_dirty`, measure_view.py:1292 only) | **survived** (5 passed) |

## Findings

### M1 (Medium) - "adopted revision is unsaved" assertion is tautological
- `tests/studio/test_closure_thread_view.py:67` calls `view._adopt(_state(revolved))`, which already sets `view.dirty = True` (`measure_view.py:318-321`).
- `tests/studio/test_closure_thread_view.py:86` then asserts `view.dirty` after the attach; it is satisfied before the attach. Mutation 6 (dropping `_adopt`, hence the dirty mark and spin/overlay refresh, at `measure_view.py:1292`) survives.
- Production code is correct (`_closure_attached` -> `_adopt` -> `_mark_dirty`), but the acceptance criterion "adopted revision stays unsaved" is untested.
- Fix: set `view.dirty = False` (or simulate a save) before `dialog.attach_button.click()` and keep the assertion; optionally assert the `draft_changed` emission.

### L1 (Low) - enable-only-for-revolved gating not tested
- `measure_view.py:494` correctly gates on `isinstance(self.design, md.DesignState)`; `open_closure_dialog` also returns early for others.
- `tests/studio/test_closure_thread_view.py:65,69` only checks None vs DesignState. Mutation 5 survives. Add an assertion that a `pf.FamilyDesign` leaves the button disabled.

### L2 (Low) - per-value provenance not carried into the export
- `closure_thread_export.py:80-88` rebuilds `BottleFinishThread` without `provenance`/`owner_measured`, and `:209` writes plain values. The Design Model parameter records per-value provenance (e.g. `t_diameter` OWNER_MEASUREMENT); the export JSON/GLB extras lose it. Traceability is still possible via `source_design_model_revision_id`, so not blocking; carrying the recorded provenance map would be more faithful.

### L3 (Low) - OCCT failures outside the caught set
- `closure_thread_export.py:385` does not check `loft.IsDone()`; a ThruSections failure raises an OCP `Standard_Failure` from `loft.Shape()`, which `closure_thread_view.py:199` (`ClosureThreadError, OSError, ValueError`) does not catch. Not reachable with validated inputs in my probes. `:417,420` also do not check `SetCVal_s`/`SetIVal_s` return values (cad_step_export does); the post-write millimetre reopen check mitigates the unit case.

### I1 (Info)
- Wall and ridges are separate overlapping bodies (chordal ridge base sits up to ~0.0016 mm inside the exact cylinder); documented as "not fused".
- Export remains enabled when stale codes are shown and the JSON does not record stale codes or the saved/unsaved state of the source revision; the geometry is finish-local so this is not a geometric error. Documented limits already cover rescaling after overall-dimension edits (stale check compares profile and feature-zone ids only).
- `_adopt` resets the height/diameter spins, so any typed-but-not-applied spin value is replaced on attach (no saved data lost).
- The fixed temp name `.packlab-closure-thread.step.tmp` in the chosen folder is overwritten/removed if a user file has that name.

## Limits

- Synthetic fixture values only; nothing here measures physical accuracy, seal performance or mould suitability.
- Offscreen Qt only; no visible-screen or real-app check by this reviewer.
- No GitHub Actions run inspected for head a62f5549.
- OCCT 7.9.3 via the installed `cadquery-ocp-novtk`; licence register not re-reviewed.

## Required to reach PASS

- Fix M1 (non-tautological unsaved/dirty assertion). L1 is a recommended one-line test addition. L2/L3 may be follow-ups.
