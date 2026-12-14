# CLAUDE_PEER_REVIEW PL-0529 station package writer V02 (re-review)

- Reviewer: Claude Code independent peer reviewer (subagent). It did not write the fixes and did not change source or TASKS.md.
- Subject: fix commit `27ac735c` on top of `8d35e182`, against the findings in V01 (`CLAUDE_PEER_REVIEW_PL0529_STATION_PACKAGE_V01.md`).
- Verdict: **PASS** (the remaining items are P3 and do not block)

## Evidence run by this reviewer
- `pytest -q tests/core/test_station_package.py tests/core/test_station_formats.py tests/packscan` (basetemp under `.claude/scratch`, deleted afterwards): 110 passed, 1 warning, exit 0.
- `ruff check` and `ruff format --check` on station_package.py, station_formats.py and both test files: clean.
- Scratch probe (deleted): the writer accepts `CAMERA_FORMAT.as_settings()` and `IPHONE_FORMAT.as_settings()` (from PL-0536), a reported angle of -1e-17, and a string angle. Results are listed below.

## V01 findings
| V01 | Status | Evidence |
|---|---|---|
| P2-1 photos.json can break its schema | FIXED | `station_package.py` validates `photo_metadata` against `photo-metadata.schema.json` before `_json` (refuses with `photo_metadata_invalid`). `_measurement` refuses non-finite or non-positive values and non-integer ISO/K with `capture_setting_invalid`. Tests: the `test_settings_that_break_photo_metadata_are_refused` parametrized cases (WB 500, ISO 2e6, inf, 100.5, NaN). |
| P2-2a NaN/inf in JSON | FIXED | `_json` uses `allow_nan=False` and maps the failure to `non_finite_value`. This covers station.json (settings, rig, run_log, joints) and photos.json. |
| P2-2b platter angle wrap / error type | FIXED, with a residual (R1) | The reported angle is validated (`platter_angle_invalid` for NaN/inf/bool), wrapped once with `% 360` and used for the sync, the prior and the record. Test: -0.05 is stored as 359.95. |
| P3-1 version deviation | Unchanged (documentation only) | The coordinator should record it as a deviation. |
| P3-2 global frame numbering | DOCUMENTED | The module docstring says the frame numbers run across all ring photos, and that the per-ring mode comes from `ring_index`/`stop_index`. |
| P3-3 incomplete sync written | FIXED | `turntable_sync_incomplete` is refused (test with a 5° offset). The prior can no longer use an angle outside the tolerance. |
| P3-4 target height vs planned tilt | NOT CHANGED (accepted as P3) | It is still a caller-supplied `target_height_mm`. It should be resolved in PL-0530, or the builder should derive it from `ProductEnvelope.target_height_mm`. |
| P3-5 refusal-code tests | MOSTLY FIXED | Now tested: `capture_id_invalid`, `photo_does_not_match_shot`, `platform_invalid`, `ios_version_required`, `photo_file_missing`. Still untested: `pose_does_not_match_shot`, `pixel_dimensions_unknown`, `image_format_unsupported` (R3). |
| P3-6 HEIC / JPEG / int truncation | FIXED / accepted | HEIC is removed from `_MEDIA`. Non-integer ISO/K is now refused, not truncated. The JPEG fill-byte edge case still fails closed. |

## Residual findings (all P3, non-blocking)
- **R1** `station_package.py` (wrap block before `TurntableAngleEvent`): in Python, `-1e-17 % 360.0 == 360.0`. A tiny negative encoder value therefore wraps to exactly 360.0, and `turntable_sync._angle` rejects it with `TurntableSyncError: measured_angle_out_of_range`. That is the original exception-type leak in a narrow edge case. Fix: `reported = float(reported) % 360.0; if reported >= 360.0: reported = 0.0`.
- **R2** A non-numeric reported angle (for example the string "1") raises a raw `TypeError` from `math.isfinite`, not `platter_angle_invalid`. Add an `isinstance(reported, (int, float))` check.
- **R3** Three refusal codes are still untested (listed above).
- **R4** The fix imports the private `container._validate_against_schema`. That is acceptable inside core, but a public helper would be cleaner.

## Honesty and authority
Unchanged from V01 and still correct (SYNTHETIC provenance, `mm_unverified`, `PRIOR_FROM_PLANNED_KINEMATICS`, `scan_master_replaced: false`, `not_recorded` when a value is missing). See the PL-0536 V01 review for the operator-source labelling of the capture-format defaults that get passed into `settings`.

## Disposition
PASS. PL-0529 can be accepted as a software-only writer. R1–R4 can be carried as follow-ups. P3-4 remains open for PL-0530.
