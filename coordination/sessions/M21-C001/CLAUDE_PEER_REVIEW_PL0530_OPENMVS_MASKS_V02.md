# CLAUDE_PEER_REVIEW - PL-0530 OpenMVS masks + edelkrone lock - V02 (delta)

Reviewer: independent Claude Code source reviewer (same reviewer as V01; not the builder).
Delta: `git diff 961e7d6f..3426d5a2` (commit 3426d5a2 "review V01 fixes"), branch `pl0530-openmvs-masks`. Date 2026-12-16.

## Verdict: PASS_WITH_FOLLOWUPS

V01 findings 1, 2, 3, 6, 7 and 8 are fixed. Finding 4 is only partly fixed. The new geometry test
is independent of OpenCV and catches parameter-order and distortion errors, but it does NOT
catch a missing +0.5 pixel-centre shift. The builder response (V01 file, line 111) says it would; my
mutation run shows otherwise. The +0.5 convention itself is correct (verified against real
COLMAP 4.2.1 in V01), so this is a CI-coverage gap, not a defect in the code.

## Evidence (mine)

- Focused tests (brief's command, basetemp `.claude/scratch/rv530n`, deleted): `35 passed in 9.24s`.
- Mutation run in scratch copies of `packlab_core` (the worktree was not edited). pytest's
  `pythonpath = core/src` in pyproject.toml puts the worktree source ahead of PYTHONPATH, so I ran
  with `-o pythonpath=` and confirmed the mutated file was the one imported:
  | mutation in `_matrix` | `test_the_warp_follows_colmaps_camera_model_pixel_by_pixel` |
  |---|---|
  | drop the +0.5 shift (both cameras) | **passes** (not detected) |
  | swap p1/p2 | fails (detected) |
  | no distortion | fails (detected) |
  | swap cx/cy | fails (detected) |
- Why the +0.5 mutation is missed: dropping the shift from both matrices moves the source sample
  by only 0.5 * (fx_old/fx_new - 1) px = 0.5 * (520/400 - 1) = 0.15 px in this test. The test
  skips any sample within 1.5 px of a block edge (`tests/core/test_station_masks.py:214`), so no
  checked pixel can change. A full-image sweep of the same setup found 0 mismatches at margins
  1.5 / 0.5 / 0.25 and only 323 at 0.1 px.
- A setup that does catch it (scratch): new camera `[200, 200, 130, 85]`, output 260x170
  (2.6x downscale, shift about 0.8 px). Correct code: 0 mismatches at every margin. Without +0.5:
  863 mismatches at a 0.5 px margin and 1,775 at 0.25 px. So a stronger downscale plus a margin of
  about 0.5 px makes the test sensitive while the correct code still passes.

## V01 findings re-checked

1. FIXED: `build_model.py` conversion now raises `BuildModelError(..., "station_masks_required")`
   when the warp fails, so the recorded "undistorted alike" claim cannot be false. Tested: an emptied
   colmap mask makes the conversion stage raise with that code (`tests/studio/test_build_station.py`).
2. FIXED: `station_masks.py` catches `cv2.error` from `imdecode` and turns it into
   StationMaskError("the mask cannot be read"). Tested with an empty file.
3. FIXED: masks whose size is not the source camera's (height, width) are refused. Tested (300x600 against 600x400).
4. PARTLY FIXED: the reference mapping (`_colmap_to_source`) is hand-written and independent of
   OpenCV (pixel +0.5, PINHOLE, OPENCV k1 k2 p1 p2, -0.5), and it checks more than 1000 pixels. It
   catches swapped p1/p2, swapped cx/cy and missing distortion. It does not catch a missing +0.5
   (see above). Fallback/refusal path test added.
6. FIXED: `<IiQQ`.
7. FIXED: `--mask-path masks` (relative; densify cwd is mvs/). In V01 I confirmed with the real
   DensifyPointCloud 2.4.0 that a relative `masks` works.
8. FIXED: `IMREAD_GRAYSCALE | IMREAD_IGNORE_ORIENTATION`.
5. Unchanged (INFO, accepted as a format guard).

## New findings

N1. LOW - `tests/core/test_station_masks.py:200,214`: the geometry test cannot detect a missing
    +0.5 (0.15 px shift against a 1.5 px exclusion margin). Fix: use a strongly downscaled new
    camera (for example `[200, 200, 130, 85]`, 260x170) and an edge margin of about 0.5 px, then
    confirm by mutation that dropping the shift fails the test.
N2. INFO - the builder response (V01 file line 111) says "a missing +0.5 would fail it". That is not
    true for the committed test; correct it with N1 or reword it.
N3. INFO - five new Turkish strings were added to `i18n.py`. I did not run the wider i18n/translation
    suites; only the focused tests above.

Scratch `C:/Users/sekip/Desktop/PackLab/.claude/scratch/rv530n*` removed. Worktree has only this untracked file.

## Builder response (V02)
- **N1 fixed.** The geometry test now uses a strongly downscaled new camera, `[200, 200, 130, 85]` with a 260x170 output, so a missing +0.5 moves samples by about 0.8 px. The block-edge margin is now 0.5 px.
  - Mutation check (scratch, source restored afterwards): the correct code passes, and with the +0.5 removed from `_matrix` the test fails.
- **N2.** The V01 response claim that the test caught a missing +0.5 was wrong for the old setup; it holds for the new one (N1).
- **N3.** `tests/studio/test_build_station.py`, which includes the TR refusal-text check, passes with the new strings.
