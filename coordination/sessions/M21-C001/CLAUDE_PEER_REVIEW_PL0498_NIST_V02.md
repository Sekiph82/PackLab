# CLAUDE_PEER_REVIEW PL-0498 NIST interop, PR #92, V02

Reviewer: Claude (independent source reviewer; not the builder or tester). Reference: my V01 report.
Reviewed: f9249dab..21f2f01d (head 21f2f01d875a4666d04b5df7c54b6db691566009) on origin/feat/pl-0498-nist-interop.
Temp worktree: .claude/worktrees/rev-pl0498-v02 (detached; removed afterwards).

## Verdict: CHANGES_REQUIRED. One false number remains in the doc: N1 below, a one-line fix. Everything else is PASS.

## What I ran myself at 21f2f01d
- pytest test_cad_step_import, test_cad_step_export, tests/ci/test_ci_data_safety, test_cad_step_roundtrip, test_pl0390_step_independent_parse: 67 passed.
- STEP/viewport tests run as in V01 (tests/core step files plus tests/studio, -k "step or viewport"): 98 passed. Running tests/studio on its own fails at collection in test_reconstruction_execution.py (ModuleNotFoundError: test_reconstruction_orchestrator). That comes from how pytest was invoked; this PR does not touch tests/studio or apps.
- ci_data_safety.py --tracked --scan-text: PACKLAB_CI_DATA_GUARD=PASS, rc 0.
- MemoryError probe: with _import monkeypatched to raise MemoryError, import_step_reference now raises MemoryError rather than StepImportError.
- I re-imported 5 files with the branch code (module path confirmed). All match the table: ctc_05 ap242-e1 now gives ('unnamed_conversion_based_unit',) with 527.05 / 12694918; ftc_08 -tg is refused with step_import_no_exact_surfaces; AP203 ctc_03 rc is INCH, 419.10, 331938; ftc_11 ap242-e2 gives 5135; ftc_11 rb gives 5129.
- The coordination/sessions/M21-C001/CLAUDE_PEER_REVIEW_PL0498_NIST_V01.md committed in 21f2f01d is identical to my V01 report (line endings aside).

## V01 findings
- D1 (unit statement): FIXED. The doc now says twelve imported rows declare INCH; I counted 12 in the table. 16.5 in = 419.10 mm is correct. The ctc_05 conversion-based unit is explained correctly.
- D2 (size caveat): FIXED. The 1170x650 compound vs the 800x450 solid, and 722.63 vs 527.05, match my V01 OCP measurements. The bounds_mm follow-up is recorded.
- D3 (FTC-09): FIXED (0.455 %; "and in size" is correct).
- L1 (MemoryError): FIXED at cad_step_import.py:100.

## New findings
- MEDIUM (N1, doc is untrue): docs/ecosystem/PL-0498_NIST_STEP_INTEROP.md, the "Same part" paragraph, lists FTC-11 among parts that "agree within 0.1 %". Its volumes are 5129 (AP203 rb) and 5135 (ap242-e2), a 0.117 % spread. The face counts (6 vs 42) also show these are different models. Every other group checks against the table when recomputed: CTC-01 0.014 %, CTC-02 5.23 %, CTC-03 0.056 %, CTC-04 0.003 %, CTC-05 1.06 %, FTC-06 <0.001 %, FTC-07 0.022 %, FTC-08 29.75 %, FTC-09 0.455 %, FTC-10 0.078 %. Fix: move FTC-11 out of the list (for example "FTC-11 by 0.12 %") or loosen the threshold.
- LOW (N2, doc wording): "Volumes are of the solids only" is not literally what the code does. BRepGProp.VolumeProperties_s runs over the whole transferred shape (cad_step_import.py:135-136). For AP203 ctc_01 and AP203-PMI ctc_05 I measured whole-shape volume = solid volume (14642824 and 12694910, with equal face counts). The extra geometry in those files has no faces, so the numbers in the table are right. Suggest "the extra geometry has no faces, so volumes equal the solids' volumes". Not blocking.
- LOW (N3, code/tests): any empty unit name from OCCT now becomes "unnamed_conversion_based_unit" (cad_step_import.py:183-185). The label assumes the cause; "unnamed_length_unit" would be more neutral. Neither this mapping nor the MemoryError re-raise has a unit test (my own probe confirms the MemoryError path). Not blocking.

## Unchanged and still PASS
The fixture bytes, -text, PROVENANCE and licence, the CI policy entry, the void-box refusal, and the broad-except semantics apart from MemoryError. I found no other regressions in the diff.

## Required to reach PASS
- Fix N1 (the FTC-11 0.1 % claim). N2 and N3 are optional.
