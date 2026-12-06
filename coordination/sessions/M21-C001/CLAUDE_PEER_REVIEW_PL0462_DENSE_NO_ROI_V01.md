# CLAUDE_PEER_REVIEW PL-0462 dense no-ROI (PR #176) V01
Reviewer: Claude (independent; own findings only). Verdict: PASS_WITH_FOLLOWUPS

## Evidence check
- Original High log: "ROI estimated ... extent (0.68,3.02,3.15)", "Point-cloud trimmed to ROI: 476708 points removed", final 2,432,182 pts.
- Re-fuse log: `--estimate-roi 0`, 2,909,501 pts. 2,432,182+476,708 = 2,908,890, so the extra points match the trim (about 600 pts of run-to-run difference).
- Re-ran cap_probe (same run/cameras): sparse top 0.326-0.327 of camera distance. Dense with ROI: 99.9% 0.294, max 0.295 (about 0.032*4.637 m = 15 cm short of sparse in these units; claim says ~20 mm, which depends on the real object scale; not re-derived). Dense without ROI: 99.9% 0.328, max 0.331, matching sparse. Supports the claim.
- pytest tests/studio/test_build_fast_preset.py: 14 passed.

## Findings
- MEDIUM (limit, not a defect): ROI box is not a pure crop. `Select neighbor views by weighting inside ROI points with 0.70` also changes view selection, so the no-ROI depth maps are re-estimated, not the same ones. The scratch re-fuse ran full DensifyPointCloud (8m44s), so it is a real no-ROI run; the claim "fusing the same depth maps" in build_model.py:94-96 comment is slightly inaccurate. Reword.
- MEDIUM: no end-to-end proof that mesh/texture stages keep the cap. ReconstructMesh log shows "Mesh trimmed to ROI: 0 removed"; with no ROI stored in scene_dense.mvs this is a no-op, and RefineMesh/TextureMesh (build_model.py:959,983) get no ROI args, but I did not see a mesh built from the re-fused cloud. Follow-up: rebuild mesh from refuse and re-probe the top height.
- LOW (isolation risk): ROI removed 16% of points (the mat/background side); the no-ROI cloud adds mat/background points, so ReconstructMesh gets a larger mesh (more faces; Fast decimates to FAST_MESH_FACES so bounded; High has no cap and RefineMesh time may rise). measure_design isolation (object/mat split) must handle them; the PR's claim "isolated later" is not tested here. Run measure_design on the re-fused cloud once.
- LOW: determinism() (build_model.py:172) joins DENSIFY_ARGS so `--estimate-roi 0` is recorded automatically; consistent. No test asserts the recorded string contains it.
- LOW: tests only assert the command flag (build_model tests mock the commands), so they cannot show the cap survives; acceptable as a regression guard, not behavioural evidence. Not tautological (they fail if the flag is dropped).
- No effect on accepted behaviour outside densify args; fast/high both changed identically.

## Follow-ups
1. Fix comment wording (depth maps are re-estimated).
2. Build mesh + measure_design on the re-fused cloud and record the result before ticking PL-0462.
3. Optionally assert `"--estimate-roi 0" in determinism(1, q)["densify"]`.

## Builder response (2026-12-06)

- MEDIUM, comment wording: fixed. The comment now says "densifying the same scene again without it (which also drops the ROI weighting of the neighbour views)".
- MEDIUM, mesh not shown: ReconstructMesh was run on the re-fused scratch cloud (2m29s, 1,229,722 vertices). cap_probe near the axis (r<0.05·d):
  - mesh without ROI: 99.9 % top 0.327·d (max 0.327);
  - original High mesh: 0.294·d (max 0.294).
  The cap survives meshing. RefineMesh/TextureMesh and the Measure & Design fit on a full High rebuild are still to be shown, so PL-0462 stays open.
- LOW (determinism assert): not added. `determinism()` joins DENSIFY_ARGS, so the recorded string follows the tested tuple.
