# CLAUDE_PEER_REVIEW: PR #93 fix/step-bounds-solids (V03) at 35dcab8a

Reviewer: independent Claude reviewer. Temp worktree used and then removed. Dataset only read, scripts run with -I.
Verdict: **PASS**

## The V02 MEDIUM finding is closed
- core/src/packlab_core/cad_step_import.py:133 is now
  `part = _part(shape, occ, "TopAbs_SOLID" if solids > 0 else "TopAbs_FACE")`.
  _part (lines 192-201) takes the kind. A file with no solid is now measured on a compound of its faces only,
  which matches the comment at line 130 and the doc at docs/ecosystem/PL-0498_NIST_STEP_INTEROP.md:35-36.
- Faceted-only files: because loose curves are now left out of the box, a tessellated file can no longer get a
  box from curves. Such a file is refused again, as it was in V01.
- New test test_a_file_without_solids_is_measured_by_its_faces (tests/core/test_cad_step_import.py:182-201) is my
  V02 reproduction (10 x 20 face + loose edge to 500,300,40). It FAILS on the 47734465 code and passes at 35dcab8a.

## Nothing else changed
- Code delta 47734465..35dcab8a: only the _part kind parameter and the call. The path for files with solids is
  the same as before (TopExp over SOLID).
- Doc delta: only the two notes I raised (whole-file Solids/faces and B-rep valid columns; sorted dimensions for STC-06).
  Both are accurate.
- I re-imported all 33 doc rows at 35dcab8a: 0 mismatches against the table. The -tg file is still refused with
  step_import_no_exact_surfaces.
- Tests: test_cad_step_import.py, test_cad_step_export.py, test_cad_step_roundtrip.py, test_pl0390_step_independent_parse.py
  and tests/studio/test_model_viewer.py: 28 passed.

## Remaining limits (not blocking)
- test_model_viewer.py has no STEP case, so the viewer mesh change is covered only by the core tests.
- NIST files are CAD references. This record proves interop and consistency, not physical accuracy.
