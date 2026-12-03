# CLAUDE_PEER_REVIEW: PR #93 fix/step-bounds-solids (V02) at 47734465

Reviewer: independent Claude reviewer. Temp worktree used and then removed. Dataset only read, scripts run with -I.
Verdict: **CHANGES_REQUIRED** (one MEDIUM: the "faces when it has no solid" fallback is not what the code does. Everything else passes.)

## What passes
- Doc table, all 33 rows: I re-imported every row through import_step_reference at 47734465 and compared all
  cells (result, units, solids/faces, valid, size, volume). 0 mismatches.
- Spreads, recomputed from my own imports and grouped by part (FTC and STC together):
  - CTC-01 0.014 %, CTC-02 0.018 %, CTC-03 0.056 %, CTC-04 0.005 %, CTC-05 0.000 %
  - FTC/STC-06 0.001 %, 07 0.000 %, 08 0.008 %, 09 0.000 %, 10 0.003 %, 11 0.111 %
  - So "within 0.12 % (FTC-11) and mostly within 0.06 %" is true.
  - Sizes match within each part when the dimensions are sorted. STC-06 is the same part in a rotated orientation; see LOW below.
  - "Twelve INCH files" is true (12 rows). The FTC-09 example, 7.5 in = 190.50 mm, is true.
  - The rewritten paragraph (the earlier 5 %/1 %/30 % spreads came from loose geometry, not from model revisions) agrees with the data.
- Faceted-only refusal: nist_ftc_08_asme1_ap242-e1-tg.stp is still refused with step_import_no_exact_surfaces (doc:66 matches my import).
- Tests: test_cad_step_import.py, test_cad_step_export.py, test_cad_step_roundtrip.py,
  test_pl0390_step_independent_parse.py and tests/studio/test_model_viewer.py: 27 passed.
- The new test test_loose_curves_and_faces_do_not_enlarge_the_part (tests/core/test_cad_step_import.py:158-179) FAILS on
  both V01 (36703174) and origin/main code, and passes at 47734465. It is a real test.
- Viewer: apps/windows-studio/src/packlab_studio/viewport.py:142-148 is the only caller. It takes vertices and triangles,
  so leaving loose faces out of the mesh is the intended visible change. test_model_viewer.py has no STEP case, so the
  viewer mesh change is covered only by the core tests.

## [MEDIUM] Files with no solid are not measured from their faces
core/src/packlab_core/cad_step_import.py:133 `part = _part(shape, occ) if solids > 0 else shape`.
When the file has no solid, the whole shape is used, loose curves and points included. That goes against
the code comment (line 130, "its faces when it has none") and the doc (docs/ecosystem/PL-0498_NIST_STEP_INTEROP.md:35-36).
Reproduced: I wrote a STEP file with one 10 x 20 mm face and one loose edge to (500, 300, 40).
At 47734465 it imports with size_mm (500.0, 300.0, 40.0).
- This is a regression against V01, where face-only boxing gave 10 x 20 x 0.
- It also brings back an old gap: a faceted-only file that carries loose exact curves gets a non-void box from
  the curves and is no longer refused (V01 refused it).
- No NIST file is affected: every exact file has solids, and the -tg file has no loose edges.
Fix: without solids, use a compound of the faces, e.g. generalise _part to take TopAbs_SOLID or TopAbs_FACE.
Add a sheet-plus-loose-curve test case.

## LOW
- "Solids/faces" in the doc table and face_count/shell_count/brep_valid still describe the whole file, not the measured part.
  For example, FTC-07 AP242 has 306 faces including 2 loose ones. Either say so in the doc or leave it as is, but do not read face_count as the part's.
- doc:29 "with matching sizes" is true only with the axes sorted (STC-06 is 247.65, 304.80, 97.79 against FTC-06 304.80, 97.79, 247.65).
