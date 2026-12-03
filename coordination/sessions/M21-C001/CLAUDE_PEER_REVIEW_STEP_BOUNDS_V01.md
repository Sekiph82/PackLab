# CLAUDE_PEER_REVIEW: PR #93 fix/step-bounds-solids (V01)

Reviewer: independent Claude reviewer (not builder/tester). Head 36703174 vs origin/main (merge-base 4cb8bf9d).
Verdict: **CHANGES_REQUIRED** (doc-truth issues: one stale example, one loose-faces gap not disclosed; code is correct for what it claims)

## Evidence I ran
- Temp worktree (now removed) at head. PYTHONPATH="core/src;apps/windows-studio/src;server/src".
- Requested glob `tests/core/test_step_roundtrip*.py` matches NO file. Pytest printed "no tests ran" and checked nothing.
  Correct files: test_cad_step_import.py, test_cad_step_export.py, test_cad_step_roundtrip.py,
  test_pl0390_step_independent_parse.py. Result: 24 passed.
- New test on old code (origin/main cad_step_import.py swapped in): test_loose_curves_do_not_enlarge_the_part FAILS
  (size assert), the other 11 pass. So the test is not tautological.
- Own OCP script, run with -I against all 33 NIST files: old box (whole shape), new box (per face), box of solids only,
  timing, and counts of loose faces/edges/vertices.
- Re-imported 7 rows through import_step_reference (CTC-01 AP203, CTC-05 AP203-PMI, CTC-03 AP242, FTC-07 AP242,
  FTC-09 AP242, STC-06, FTC-08 -tg). All match the doc table exactly. The -tg file is still refused with step_import_no_exact_surfaces.

## 1. Correctness: OK for loose edges and vertices
core/src/packlab_core/cad_step_import.py:130-138. Bounding each face with AddOptimal(useTriangulation=False) leaves out
loose edges and vertices. The faceted-only refusal still works: the -tg file has 1 face with triangulation only, so
the box is void and the file is refused. The change also makes refusal stricter: a faceted file with loose exact
curves used to get a non-void box and was not refused; now it is. That is an improvement.

## 2. Speed and size: no regression
Box time old vs new is within noise on the big files (about 450-700 ms for both, e.g. CTC-04 594 vs 622 ms, FTC-07 562 vs 500 ms).
On tiny files the new code is a few ms slower (CTC-03 0.9 -> 5.1 ms), which does not matter.
Sizes changed only where the file has loose geometry. On 23 files they did not change.

## 3. Doc truth
- [MEDIUM] docs/ecosystem/PL-0498_NIST_STEP_INTEROP.md:17 still says "for example CTC-03, 16.5 in = 419.10 mm".
  419.10 was the curve-inflated X size. The new table (lines 48/58) gives CTC-03 as 302.96 x 485.44 x 162.68, so the
  example is now false. Use e.g. CTC-05 527.05 mm = 20.75 in or FTC-09 190.50 mm = 7.5 in.
- [MEDIUM] Loose FACES still make some parts bigger, and the doc does not say so. FTC-07 AP242 (doc:68) and STC-07 (doc:75)
  have 2 faces outside the solid. Their face box Z is 257.69, the solid box Z is 222.71, and AP203 FTC-07 (doc:52) gives 222.71.
  So FTC-07 sizes still differ by 34.98 mm across files. Lines 36-40 ("box of the file's faces ... now give the same size")
  are literally true for CTC-01/CTC-05, but a reader would take them to mean the inflation is gone, and for FTC-07 it is not.
  Also, the earlier follow-up was "bound the solids only", but the fix bounds faces.
  Recommended code fix: when solid_count > 0, bound the solids and fall back to faces only if there are none. In my
  script the solids-only box matches across files for all parts, FTC-07 included (222.71 for AP203, AP242 and STC-07),
  and keeps the -tg refusal (0 solids, faces fall back to void). If that is not done, disclose the FTC-07/STC-07 loose-face gap in the doc.
- Recomputed per-part statements from the table. All correct: CTC-01 0.014 %, CTC-03 0.056 %, CTC-04 <0.01 %, FTC-06 <0.01 %,
  FTC-07 0.02 %, FTC-10 0.08 %, FTC-11 0.117 % (0.12), FTC-09 0.455 % (0.45) with the same size 190.50/3.04/279.40 in AP203, AP242 and STC-09,
  CTC-02 5.23 %, CTC-05 1.06 % (1.1), FTC/STC-08 29.75 % (29.8). CTC-01 and CTC-05 are now the same size in all their files, which is true.
- [LOW] doc:39-40 "Volumes and areas were always from the faces". True, but they include the loose faces too
  (e.g. FTC-07 AP242 area). Not changed by this PR.

## 4. Test
tests/core/test_cad_step_import.py:158-177 is a real regression test (fails on old code). It covers loose edges only;
there is no loose-face case (see above).

## Unchanged behaviour
volume/area/mesh/refusal paths and units are unchanged. bounds_mm/size_mm have no other consumers in core/apps/server.
