# CLAUDE_PEER_REVIEW PL-0530 second slice (station masks + pose priors) V03

- Reviewer: independent Claude Code reviewer subagent (did not author the code). Re-review of V02.
- Scope: `git diff ea3ab45c..c7db8634`, branch `pl0530-masks-poses`, head `c7db863402a51fa8d30502e223c9c1cb9a49563a`.
- Verdict: **PASS_WITH_FOLLOWUPS**. The blocking V02-1 is fixed and confirmed against a real COLMAP 4.2.1
  database. V02-2 is fixed for the cases I probed. The follow-ups below are non-blocking, and the real
  station, camera and backdrop evidence is still outstanding.

## Reviewer's own runs
- Focused tests: test_station_masks.py, test_station_build.py, test_build_station.py, test_build_fast_preset.py and
  test_build_model.py (explicit paths, basetemp `.claude/scratch/rv530d`, deleted afterwards): 59 passed.
- `ruff check` and `ruff format --check --config "format.line-ending = 'auto'"` on the 4 changed .py files: clean.
  `mypy` on station_masks.py and build_model.py: no issues.
- Real COLMAP 4.2.1 probe (reviewer scratchpad script `v03_probe.py`). 3 JPEGs with a hand-built EXIF block
  (Make plus Orientation, run once with 1 and once with 6) went through `feature_extractor`, then
  `canonicalize_image_ids`, then `write_position_priors`:
  - Before: 3 rows with `coordinate_system = -1`.
  - `write_position_priors` returned 3 (removed).
  - After: 3 Cartesian rows (`coordinate_system = 1`) joined to `0000/0001/0002_x.jpg` in order, with the given
    centres.
  - V02 already showed real WGS84 GPS rows (`coordinate_system = 0`); those are also deleted, since 0 != 1.
- Edge-rule probe (1200x900, plain backdrop, textured table in the bottom 30/40/45%): all three are now refused
  with "the object runs along most of the picture edge". In V02 they were accepted.
- Builder's synthetic render: all 80 masks are still accepted. The per-side rule causes no false refusal there.

## V02 findings status
- V02-1 (MEDIUM-HIGH, UNDEFINED EXIF priors): **fixed**. build_model.py:587-589 now deletes
  `coordinate_system != 1`, existing Cartesian rows are still refused, and the stage log says "photo EXIF priors
  replaced". The test inserts a -1/NaN row and a WGS84 row and expects 2 removed. My real-engine probe above
  confirms it.
- V02-2 (MEDIUM, edge share): **fixed for the probed cases**. `MAX_SIDE = 0.9` is checked per side
  (station_masks.py:138-140), and a test covers a textured table in the bottom 45%.
- V02-3 (LOW, double decode in `_same_size`): unchanged. Cost only.

## Remaining follow-ups (non-blocking)
1. LOW: the per-side rule can refuse a valid photo. If a low-ring photo frames the platter edge to edge across the
   bottom (platter covering more than 90% of the bottom row), it will be refused. This fails closed. Confirm on
   the real station framing (PL-0533/PL-0534).
2. LOW (V01 F4): the made-mask SHA-256 is only in the feature-stage log, not in the recorded build configuration.
3. LOW (V01 F6): HEIC station photos need package masks, and those masks are not size-checked. Documented; the
   station iPhone format is JPEG.
4. LOW (V02-3): `_same_size` decodes each photo a second time.

## Not verified
- EXIF from a real station camera or iPhone (the -1 rows were reproduced only with hand-built EXIF blocks).
- Real backdrop, rig kinematics and camera accuracy. The priors are planned kinematics and the mm figures are
  unverified.
- The Studio features and mapping stages end to end on real COLMAP; GitHub Actions for this head.
