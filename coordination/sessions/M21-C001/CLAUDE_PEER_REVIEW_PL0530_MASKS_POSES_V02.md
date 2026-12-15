# CLAUDE_PEER_REVIEW PL-0530 second slice (station masks + pose priors) V02

- Reviewer: independent Claude Code reviewer subagent (did not author the code). Re-review of V01.
- Scope: `git diff d577cb8b..ea3ab45c`, branch `pl0530-masks-poses`, head `ea3ab45c3bb312dd51c4241570524e264e55d5be`.
- Verdict: **CHANGES_REQUIRED**. F1 and F5 are fixed. F2 is fixed for real GPS, but real COLMAP 4.2.1 also writes
  UNDEFINED prior rows (`coordinate_system = -1`, NaN position) for any JPEG with an EXIF Orientation tag. The
  fix does not delete these rows, so a station build with priors still stops on photos like these
  (finding V02-1). The fix is one line.

## Reviewer's own runs
- Focused tests: test_station_masks.py, test_station_build.py, test_build_station.py, test_build_fast_preset.py and
  test_build_model.py (explicit paths, basetemp `.claude/scratch/rv530c`, which I deleted): 59 passed.
- `ruff check` and `ruff format --check --config "format.line-ending = 'auto'"` on the 7 changed .py files: clean.
  `mypy` on station_masks.py and build_model.py: no issues.
- Real COLMAP 4.2.1 (`OwnerDev\engines\colmap\bin\colmap.exe`) on synthetic JPEGs with hand-built EXIF. Scripts
  are in the reviewer's session scratchpad (v02_check.py, v02_gps.py, v02_orient.py, v02_edge.py).
  - EXIF Orientation=6 photos, 600x450 stored: `read_image` now gives 450x600 rows x cols, so the made mask is
    (450, 600). COLMAP stores the camera as 600x450. With the made mask, keypoints stay inside the object box
    (x 246-353, y 77-378 for an object at x 250-350, y 80-380). **F1 fixed.**
  - Full GPS EXIF (lat/lon/alt): COLMAP writes `coordinate_system = 0` (WGS84) rows. After
    `canonicalize_image_ids`, `write_position_priors` deletes them and returns 2. **F2 fixed for this case.**
  - Orientation tag only, Orientation=1 or 6, with or without Make: COLMAP writes one row per image with
    `coordinate_system = -1`, position (NaN, NaN, NaN) and covariance/gravity blobs. A Make-only EXIF block writes
    no row. A GPS block without altitude also gave a -1/NaN row. `write_position_priors` then raises
    "COLMAP database already has pose priors". See V02-1.
  - Builder's synthetic render (80 photos): all 80 masks still accepted under the new edge rule, IoU mean 0.947,
    min 0.924. No false refusals.
  - Edge rule probe (1200x900, plain backdrop, textured table covering the bottom fraction f):
    f = 0.30/0.40/0.45 are ACCEPTED, with the whole table kept as "object"; f = 0.55/0.70 are refused.
- My stray V01 full-suite background run (pytest, basetemp `rv530b`) was still running. I stopped it (my two
  python processes only) and removed `rv530b`. No result from it is used as evidence.

## V01 findings status
- F1 (HIGH, EXIF orientation): **fixed**. `IMREAD_IGNORE_ORIENTATION` is at station_masks.py:61-62. `_same_size`
  (build_model.py:554-559) checks JPEG/PNG/TIFF package masks against the stored size. Tests cover it: a hand-built
  EXIF JPEG in test_station_masks.py and a wrong-size package mask in test_build_station.py.
- F2 (MEDIUM, GPS priors): **partly fixed**. See V02-1.
- F3 (MEDIUM follow-up, keyer fails open): **partial, as stated**. The docstring now documents the
  contrasting-backdrop requirement. `MAX_EDGE` catches only tables covering more than about half the frame.
  See V02-2.
- F4 (LOW, made-mask digest only in the stage log): unchanged. Still a follow-up.
- F5 (LOW, prior order): **fixed**. build_model.py:583-586 requires the 4-digit prefix to equal the row index,
  and a test covers the gap case.
- F6 (LOW, HEIC): unchanged and documented. HEIC package masks also skip the size check (build_model.py:921,
  "HEIC is decoded later").

## New findings
1. **V02-1 MEDIUM-HIGH (blocking): UNDEFINED EXIF priors still block station pose priors.**
   `apps/windows-studio/src/packlab_studio/build_model.py:587-591` deletes only `coordinate_system = 0`. Real
   COLMAP 4.2.1 writes a `-1` (UNDEFINED) row with a NaN position for JPEGs that carry an EXIF Orientation tag.
   Virtually every camera and iPhone JPEG carries one. Such a station build therefore stops after feature
   extraction with an uncoded "COLMAP database already has pose priors". This fails closed but makes the
   pose-prior half of this slice unusable on real photos. The builder's e2e passed only because the render
   (cv2.imencode) has no EXIF.
   Fix: delete every non-CARTESIAN row (`WHERE coordinate_system != 1`), or every row with sensor type CAMERA,
   since the station prior supersedes them. Keep refusing existing CARTESIAN rows. Add a test with a -1/NaN row.
2. **V02-2 MEDIUM (follow-up, not blocking): the edge-share rule leaves the common case open.**
   station_masks.py:137-141. The share is averaged over all four sides. A textured table in the bottom 45% of a
   4:3 photo passes, with the table kept as object (reviewer probe). Suggestion: also refuse when any single side
   is mostly object (for example over 90% of the bottom row), or require the bottom half-sides to be keyed. Track
   this until a real backdrop proves it (PL-0533/PL-0534).
3. **LOW: `_same_size` decodes every photo a second time.** build_model.py:557. The photo is already decoded when
   no package mask exists. This is only a cost, not a correctness issue.

## Not verified
- Real station/iPhone JPEG EXIF (the -1 rows were reproduced only with hand-built EXIF blocks).
- Real backdrop, rig and camera accuracy; Studio stages end to end on real COLMAP; GitHub Actions for this head.

## Builder response (2026-12-15)
- V02-1 fixed: every non-CARTESIAN prior row (GPS and UNDEFINED/NaN EXIF rows) is replaced; existing CARTESIAN rows still refused; test adds a -1/NaN row (2 replaced).
- V02-2 fixed in code: a mask that covers more than 90 % of any one side is refused as well (textured table in the bottom 45 % tested). Real backdrop proof stays with PL-0533/PL-0534.
- LOW (double decode): not changed, cost only.
