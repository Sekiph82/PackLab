# CLAUDE_PEER_REVIEW PL-0530 second slice (station masks + pose priors) V01

- Reviewer: independent Claude Code reviewer subagent (did not author the code).
- Scope: `git diff origin/main...HEAD`, branch `pl0530-masks-poses`, head `d577cb8b`, base `798176cf`.
- Verdict: **CHANGES_REQUIRED** (one High finding: an EXIF-rotated photo gets a mask whose geometry does not match what COLMAP sees, and the build continues anyway. Small fix.)

## Independently verified (reviewer's own runs)
- Focused tests (the 4 files named in the brief): 37 passed. The brief's figure of "78 focused tests" did not
  come from those files; the extra 41 must be other files. Wider build tests (`tests/studio/test_build_model.py`,
  `test_build_smoke.py`, `test_build_texture_fallback.py`, `test_build_page_clarity.py`, and `tests/core -k station|build|i18n|turkish`):
  172 passed.
- `ruff check` and `ruff format --check --config "format.line-ending = 'auto'"` on the 7 changed .py files:
  clean. `mypy` on station_masks.py, station_build.py, build_model.py: no issues.
- COLMAP 4.2.1 `pose_priors` schema in the real DB (`.claude/scratch/pl0530pp/run/work_priors/db.db`) matches the
  INSERT. In that DB: 80 rows, corr_sensor_type 0, coordinate_system 1, blob lengths 24/72/24, and corr_data_id
  joins to images in name order. The enums match COLMAP (SensorType CAMERA=0, CoordinateSystem CARTESIAN=1, WGS84=0).
  The real `pose_prior_mapper -h` lists every option the code passes (`--overwrite_priors_covariance`,
  `--prior_position_std_{x,y,z}`, `--use_robust_loss_on_prior_position`, `--Mapper.random_seed`, `--Mapper.num_threads`).
- I recomputed the camera-centre error from `work_priors/txt/images.txt` against `truth.json`, with no alignment:
  80 images, median 2.32 mm, max 3.10 mm. This matches the builder's claim, and the model really is in the prior
  (object) frame. Limit: the e2e script calls COLMAP directly (exhaustive matcher, its own command line). It does
  not run the Studio `features`/`mapping` stage functions end to end on the real engine. Synthetic render only.
- `camera_to_object` row-major translation indices 3/7/11 are the camera centre in the object frame: correct.
- iPhone (non-station) path: `mask_args` only when `ring_of`; the archive only when `mask_of`; the mapper stays
  `mapper` when `station_priors_written` is false (reset on every features run). No regression found, and tests
  cover the plain-mapper case.
- Mask filename `<mask_path>/<image name>.png` with name = the working image name (`0000_x.jpg.png`): correct
  for COLMAP.

## Findings

1. **HIGH: EXIF orientation mismatch gives a silently wrong mask.** `core/src/packlab_core/station_masks.py:52`
   decodes with `cv2.IMREAD_COLOR`, and OpenCV applies the EXIF Orientation tag. COLMAP 4.2.1 does not. The
   reviewer reproduced both: a 400x300 JPEG with Orientation=6 decodes in cv2 as 300x400 (only
   `IMREAD_IGNORE_ORIENTATION` gives 400x300), while COLMAP records the camera as 400x300. Fed a mask in the
   rotated size, COLMAP 4.2.1 printed no error or warning. It kept 490 of 1239 keypoints, dropped every keypoint
   with x >= 300, and masked the rotated region. So the build goes on with the wrong pixels masked. This breaks
   the "refuse rather than guess" contract. iPhone JPEGs (a supported station camera, PL-0528/PL-0536) and
   cameras on a tilting head, especially for the top-down shot, often carry Orientation != 1.
   Fix: decode with `cv2.IMREAD_COLOR | cv2.IMREAD_IGNORE_ORIENTATION`, and add a test with an EXIF-rotated
   JPEG. Preferably also refuse (`station_masks_required`) any package mask (line ~899 of build_model.py) or made
   mask whose size differs from the photo's stored pixel size.

2. **MEDIUM: EXIF GPS priors make a station-with-priors build fail.** `apps/windows-studio/src/packlab_studio/build_model.py:571`.
   `write_position_priors` refuses a database that already has priors. COLMAP's feature extractor writes WGS84
   priors from photo GPS EXIF, which the existing `canonicalize_image_ids` comment at lines 226-237 already
   expects. An iPhone station run with Location on would therefore stop after feature extraction with an uncoded
   `BuildModelError` ("already has pose priors"). This fails closed, but the cause is predictable and avoidable.
   Suggestion: for a station run with station priors, delete the WGS84 rows (the station prior supersedes them;
   record that) or refuse with a coded, translated message. Add a test. (Inferred from the code comment and
   COLMAP behaviour; not reproduced with a GPS-tagged JPEG.)

3. **MEDIUM (follow-up): the keyer can fail open on a non-uniform table, and fail badly on a backdrop-coloured product.**
   `station_masks.py:96-125`. Only the backdrop needs 2 uniform edge half-sides. A textured or woodgrain table
   whose edge pieces are rejected is not keyed, so it becomes "object". The static table then matches itself,
   which is the very problem the masks exist to prevent. `MAX_OBJECT=0.85` will not catch this. The opposite
   case also exists: a white matte HDPE bottle on a white backdrop touches the edge-connected background and is
   cut away. Unless the label pieces are below `MIN_OBJECT`, the photo passes with a partial mask. Suggestions:
   refuse when the object region touches the picture edge across a large share of one side, or when two or
   fewer sides are usable, and document the contrasting-backdrop requirement in the station guide. Tests cover
   only synthetic uniform backdrop and table.

4. **LOW: made-mask provenance is only in the stage stdout.** `build_model.py:905` and the mask_note. The
   per-mask SHA-256 digest and the package/made counts go into the feature-stage log text. The build record
   (`recorded`) carries `station_masks_to_make` and the method string, but not the made-mask digest.
   Suggestion: record the digest in facts or the build record so it can be traced.

5. **LOW: the prior-to-image join depends on lexical name order matching capture order.** `build_model.py:567`.
   The rows are ordered by name and zipped with `keys`. This is correct while the 4-digit position prefix holds
   (fewer than 10000 photos) and the names are unique. Passing the expected working names and asserting
   equality would make a mismatch fail closed instead of relying on ordering.

6. **LOW: HEIC station photos with no package mask are always refused.** `build_model.py` features loop:
   "HEIC photos need a mask in the package". This fails closed and is documented. The station's iPhone format is
   JPEG (`station_formats.py:101`), so the impact is small. Note it as a known limitation.

7. **INFO: test quality.** `test_station_priors_go_to_the_database_and_select_the_pose_prior_mapper` monkeypatches
   `canonicalize_image_ids` and uses a two-table hand-made schema, so the Studio stage is never exercised
   against a real `database_creator` schema in CI. That is acceptable with the separate real-engine evidence
   above. The mask tests check coverage, the edge bound, refusals, determinism and PNG depth against known
   synthetic truth; they are not tautological.

## Not verified
- Real station backdrop, real camera/iPhone photos, rig kinematics accuracy (PL-0533/PL-0534). Priors are planned
  kinematics, and "mm" stays unverified.
- The Studio features and mapping stages run end to end on real COLMAP (the e2e used its own command line).
- GitHub Actions for this head (none inspected).

## Builder response (2026-12-15)
- F1 fixed: `read_image` decodes with `IMREAD_COLOR | IMREAD_IGNORE_ORIENTATION`; package masks are checked against the photo's stored size (`_same_size`, `station_masks_required` "the mask is not the size of the photo"); test with an Orientation=6 JPEG and a turned package mask.
- F2 fixed: `write_position_priors` removes WGS84 (EXIF GPS) priors before writing the station priors and returns the count; the feature log records "N photo GPS priors replaced"; other existing priors are still refused. Tested with a GPS row.
- F3 partly: a mask that runs along more than half of the picture edge is refused (textured table case, tested). White product on white backdrop cannot be detected; documented in the module (contrasting backdrop required). The synthetic 80-photo set still passes (IoU mean 0.947).
- F5 fixed: priors refuse rows whose 4-digit position prefix does not equal their index (tested).
- F4, F6: not changed (made-mask digest stays in the stage log; HEIC needs package masks, fails closed).
