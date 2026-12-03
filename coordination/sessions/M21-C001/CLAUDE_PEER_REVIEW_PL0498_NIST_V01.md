# CLAUDE_PEER_REVIEW PL-0498 NIST interop, PR #92, V01

Reviewer: Claude (independent source reviewer; not the builder, tester, CHATGPT_AUDIT or CODEX_PEER_REVIEW).
Reviewed: origin/main...origin/feat/pl-0498-nist-interop at 049ca20b plus f9249dab (CI policy). Base origin/main 479e9004.
Temp worktree: .claude/worktrees/rev-pl0498-v01 (detached; removed afterwards).

## Verdict: CHANGES_REQUIRED (docs only; the code, fixture, licence and CI policy are PASS)

## What I ran myself
- pytest tests/core/test_cad_step_import.py tests/core/test_cad_step_export.py at 049ca20b: 18 passed. At f9249dab, with tests/ci/test_ci_data_safety.py added: 62 passed.
- tools/ci/ci_data_safety.py --repository . --tracked --scan-text at f9249dab: PACKLAB_CI_DATA_GUARD=PASS, rc 0.
- Related STEP/viewport tests (step_roundtrip, pl0390, tests/studio -k "step or viewport"): 98 passed.
- Tautology check: I ran the branch tests against the origin/main cad_step_import.py. test_faceted_only_and_kernel_failures_are_refusals FAILS there and passes on the branch. The FTC-11 interop test passes on both (it is a regression test).
- Original crash reproduced with origin/main code on nist_ftc_08_asme1_ap242-e1-tg.stp: it raises Standard_ConstructionError("Bnd_Box is void"). The branch gives StepImportError step_import_no_exact_surfaces.
- I re-imported 7 rows with the branch code (module path confirmed to be the temp worktree). All match the doc table exactly: ftc_08 -tg (refused), AP203-PMI ctc_05, ctc_05 ap242-e1, AP203 ctc_03 rc, ftc_09 ap242-e1, AP203 ftc_09 rd, stc_08.

## 1. Broad except (core/src/packlab_core/cad_step_import.py:98-103)
- PASS. It catches Exception, so KeyboardInterrupt and SystemExit propagate. The order `except StepImportError: raise` keeps every existing code unchanged. `from error` keeps the cause.
- OCP exceptions (for example OCP.Standard.Standard_ConstructionError) derive directly from Exception. There is no common Standard_Failure base, so a narrower catch is not practical. The broad catch is the pragmatic choice.
- LOW (L1): MemoryError is converted to `step_import_kernel_error: MemoryError`. In the viewport (apps/windows-studio/src/packlab_studio/viewport.py:146-147) this shows as ViewportErrorCode.CORRUPT. Running out of memory is reported as a corrupt file. Suggest `except MemoryError: raise` (or a separate code). Not blocking.
- LOW (L2): Python bugs inside _import/_mesh/_declared_units (AttributeError, TypeError) now also appear as kernel_error refusals rather than crashes. The type name in the code and the chained cause limit the damage. Accepted trade-off; noted.

## 2. Void-box refusal (cad_step_import.py:132-133)
- PASS. The check runs before box.Get(), which is exactly where OCCT threw. Good files run through unchanged code, with only an IsVoid() call added. All 7 spot-checked rows match the table.
- Test (tests/core/test_cad_step_import.py:130-155): it monkeypatches AddOptimal_s to do nothing, which gives a void box, and BRepCheck to raise. It proves both branches without the real -tg file. That is acceptable because the -tg file is kept outside Git. It is not a real-file test of the -tg case; the doc and the local evidence cover that.

## 3. Fixture, -text, licence
- PASS. Fixture SHA-256 a5abfea4...650d equals PROVENANCE.md, the git blob (`git cat-file`), the extracted file, and the zip member read straight from NIST-PMI-STEP-Files.zip. The zip SHA-256 8fa78429...1911 and its size of 13,976,599 bytes match. CRLF endings are preserved. `git check-attr` reports text: unset for the file (.gitattributes:5).
- f9249dab (tools/ci/ci_safe_data_policy.json:15-18): the LF-canonical SHA-256 ee5ac756...5d37 and 7461 bytes match my own computation. tools/ci/ci_data_safety.py:257-282 hashes LF-canonical text for this suffix. Putting it under approved_project_assets rather than approved_synthetic_fixtures is correct, because it is public real data. PASS.
- Licence: I fetched the NIST page live. Its "Disclaimers" section says verbatim: "The test cases, CAD models, and STEP files can be used without any restrictions." It also asks for acknowledgement and does not allow the NIST logo in promotional materials. PROVENANCE.md:9-11 quotes and summarises this correctly, and its acknowledgement line meets the request. The page also says use "does not imply a recommendation or endorsement ... by NIST". Adding that sentence is optional.
- The fixture header has no vendor or originating-system strings (FILE_NAME authorisation fields are empty), so it is safe for the PUBLIC repo.

## 4. Evidence doc (docs/ecosystem/PL-0498_NIST_STEP_INTEROP.md). CHANGES_REQUIRED
- MEDIUM (D1), line 16: "every one with a valid B-rep and its declared unit (one CTC-03 file declares INCH ...)" is untrue twice over.
  (a) 12 imported rows declare INCH, not one: AP203 ctc_03 and ctc_05, ftc_06/07/08/09, AP203-PMI ctc_03 and ctc_05, ap242 ftc_07 and ftc_08-e2, stc_07, stc_09.
  (b) nist_ctc_05_asme1_ap242-e1.stp (line 57) declares CONVERSION_BASED_UNIT('inch',...) at file line 14180, but PackLab reports declared_length_units ('',). So PackLab does not report its declared unit. The geometry is still scaled correctly: 527.05 mm = 20.75 in, matching the AP203 file. State this, and say that this one file's declared unit is not surfaced.
- MEDIUM (D2), table lines 34-51: the "Size mm" column is the bounding box of the whole transferred compound, not of the part. I checked with OCP directly. AP203 ctc_01_rd gives 1170x650x150 for the whole compound but 800x450x150 for its single solid, the same as ap242-e1. AP203-PMI ctc_05 gives 722.63 for the compound but 527.05 for the solid. The volumes agree to <0.02 %, so these size differences come from extra non-solid geometry in the file, not from different parts. The doc gives no warning and lists these as part sizes. Add a caveat. Suggested follow-up (not this PR; the behaviour predates it): bounds_mm in cad_step_import.py:130-134 includes non-solid geometry, so size_mm can overstate the part.
- LOW (D3), lines 22-25: "agree within 0.1 % for most parts" with three exceptions listed leaves out FTC-09. Its volumes are 136445 for AP203 and STC versus 137066 for ap242-e1 (0.45 %), and its bounding boxes also differ (190.50x3.04 vs 227.03x5.25). Either list it or loosen the claim.
- The remaining statements check out: zip URL, size and hash; README quotes ("generated by different CAD software", names removed, -tg is tessellated); the STC "based on the FTC" quote; the CTC-02, CTC-05 and FTC/STC-08 percentages (5.2 %, 1.06 %, 29.8 %); EXTERNAL_CAD_REFERENCE and no physical-accuracy claim; PMI not read.

## 5. Do the tests prove the behaviour?
- Yes for the two new code paths: the negative test fails on main. FTC-11 checks the hash, the declared unit, solids, B-rep validity, the 63x63x3 size and the authority fields. It does not check the INCH path from a real foreign file (a fixture like ftc_09_rd is not in Git). Optional.

## Required to reach PASS
- Fix D1 and D2 in the doc. D3 is recommended. L1 is optional (re-raise MemoryError).
