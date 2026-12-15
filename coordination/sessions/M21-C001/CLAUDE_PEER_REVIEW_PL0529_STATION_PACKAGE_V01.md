# CLAUDE_PEER_REVIEW PL-0529 station package writer V01

- Reviewer: Claude Code independent peer reviewer (subagent). It did not write the implementation and did not change source or TASKS.md.
- Subject: commit `8d35e182` on branch `pl0525-station-setup` (parent `1804e89c`).
- Files: `schemas/packscan/manifest.schema.json`, `core/src/packlab_core/station_package.py`,
  `tests/core/test_station_package.py`, `docs/development/PL-0525_AUTOMATED_CAPTURE_STATION_PLAN.md`
  (PL-0529 "As built" and "Deferred" notes), compared with the TASKS.md line 1034 and the plan section.
- Verdict: **PASS_WITH_FOLLOWUPS** (no P0/P1; two P2 items should be fixed before PL-0530 relies on the writer)

## Evidence run by this reviewer
- `pytest -q tests/core/test_station_package.py tests/packscan tests/core/test_turntable_sync.py tests/tools/test_offline_version_inventory.py tests/studio` (QT_QPA_PLATFORM=offscreen, PYTHONPATH core/src;apps/windows-studio/src;tests/core): 883 passed, 4 skipped, 2 warnings (12m23s), exit 0.
- `ruff check` and `ruff format --check` on both changed .py files: clean.
- Diff scan for personal paths, e-mail addresses, secrets and supplier data: nothing found. Public-repo hygiene OK.
- Scratch probe (not committed) on the owner's 81-shot synthetic run, with the pre-commit schema taken from `git show 8d35e182^`:
  - the default photos.json validates against `photo-metadata.schema.json`: True
  - the old (pre-commit) manifest schema rejects the station manifest: True. An old reader fails closed with `schema_invalid` and does not crash.
  - turntable parameters for ring 1 stop 0: `frame_index=16`, `frame_count=80`. The values are global across rings.
  - pose prior for ring 0 stop 1 (platter reported 22.6 deg): station camera (-854.8, 0, 350.7) becomes object-frame position (-789.2, -328.5, 350.7). That is a CCW azimuth of 202.6 deg, so relative to the object the camera moves opposite to a clockwise-from-above platter turn. The sign is correct.
  - `settings={"white_balance_k": 500, "iso": 2e6}`: the writer accepts this and the package validates, but photos.json **fails** `photo-metadata.schema.json`.
  - `settings={"exposure_s": inf}`: the writer emits the non-standard JSON token `Infinity` in photos.json.
  - `joints_reported={"tilt": nan}`: the writer emits the non-standard JSON token `NaN` in station.json.
  - platter reported at -0.05 deg: the writer raises `TurntableSyncError: measured_angle_out_of_range`, not `StationPackageError`.
  - platter reported 5 deg off: the package is written with `turntable_sync.status = INCOMPLETE`, and every ring photo has `turntable_mode_parameters = null`.

## Backward compatibility and versioning
- The old schema had `required ["platform","model","os_version"]` and `platform const "iOS"`. The new schema has `required ["platform","model"]` plus an if/then rule that requires `os_version` and forbids `make`/`firmware` for iOS. Every manifest that was valid before is still valid: the iOS keys are unchanged, and `make`/`firmware` did not exist before (`additionalProperties: false`). `tests/packscan` (fixtures) and the Swift key-set parity test pass. The Swift mirror (PackLabCaptureTests.swift:1133-1136) asserts `platform == "iOS"` and keys within {platform, model, os_version, device_identifier, lens}, and these keys still satisfy the revised schema.
- Keeping 1.0.0 is acceptable here, for these reasons:
  - `container._version_error_code` treats any version other than 1.0.0 as unsupported, so a 1.1.0 bump would make every reader built before the bump reject even old-style iOS packages written by new code. It would also force an iOS/Swift and offline_version_inventory change.
  - Old readers given a station package fail closed with `schema_invalid` and do not crash. `import_report.py:112-150` stringifies `mode` and `platform`. `pre_reconstruction_qa._coverage_component` (core/src/packlab_core/pre_reconstruction_qa.py:468-522) falls through to `capture_mode_has_no_declared_coverage_target`. `matching._capture_mode` raises the typed `UnsupportedCaptureMode` for "station".
- The cost of keeping 1.0.0: "1.0.0" no longer names one fixed schema, and an old Studio reports `schema_invalid`, not `unsupported_future_version`, for a station package. The plan text ("version the schema and the Swift mirror together") is not literally followed. The As-built note explains the decision. See P3-1.

## Findings

### P2-1 Writer can emit a photos.json that violates photo-metadata.schema.json (not detected anywhere at write time)
`core/src/packlab_core/station_package.py:131-136` (`_measurement`) accepts any positive finite or infinite number:
- `white_balance_k` below 1000 or above 100000 violates the schema `minimum`/`maximum`.
- `iso` above 1000000 violates the schema.
- `inf` is serialized as `Infinity`.

`write_packscan` (core/src/packlab_core/packscan/container.py:519-) validates only the manifest, not photos.json. So the package passes `validate_packscan`, then fails later in `reconstruction_workspace._read_photo_metadata` (apps/windows-studio/src/packlab_studio/reconstruction_workspace.py:633), possibly with a strict-JSON parse error first. The test only checks the default iso=100 path and never validates photos.json against its schema.

Fix: validate the photos.json body against `photo-metadata.schema.json` before `write_packscan` and refuse with a `StationPackageError`. Reject non-finite settings. Add a test that validates the produced photos.json and a negative test for out-of-range or infinite settings.

### P2-2 Non-finite and out-of-range values in free-form/reported fields
- `station_package.py:162` uses `json.dumps` with the default `allow_nan=True`. NaN or inf in `joints_reported` (line 278), `capture_settings` (line 297), `rig` (line 298) or `run_log` is written as `NaN`/`Infinity` into station.json. Those tokens are not RFC 8259 JSON, so strict readers (Swift JSONSerialization, many others) reject the file. Use `allow_nan=False` (and map the error to a `StationPackageError`) or validate the values.
- A reported platter angle outside [0, 360), for example -0.05 or 360.02 from a real encoder, is passed raw to `TurntableAngleEvent` (lines 240-245). It escapes as `TurntableSyncError`, not as the module's own `StationPackageError`. The pose prior at line 258 already applies `% 360.0`, so normalisation is inconsistent within the same function. Either normalise the reported angle once, or refuse it with a `StationPackageError` code.

### P3-1 Plan text vs as-built versioning
The plan section (PL-0525 plan, "PL-0529 Station package writer and schema extension") says "version the schema and the Swift mirror together". The As-built note documents the opposite decision. I accept the decision for the reasons above. The coordinator should record it explicitly as a deviation, and should note that pre-PL-0529 Studio builds reject station packages as `schema_invalid`.

### P3-2 turntable_mode_parameters semantics across rings
`synchronize_turntable_angles` is called once for all 80 ring photos (station_package.py:284-287). Each photo therefore gets `frame_count=80` and a global `frame_index` from 0 to 79, not a per-ring index or per-revolution count. That is fine for one station.json, but if PL-0530 copies these parameters into a per-frame `turntable` capture_mode, `pre_reconstruction_qa` reports `expected_frame_count=80` for a 16-stop revolution. Either document "global over ring photos" in station.json and the plan, or run the sync per ring.

### P3-3 Sync INCOMPLETE is not refused and not surfaced in the manifest
A run whose reported platter angle is outside tolerance is written with `turntable_sync.status = "INCOMPLETE"` and null per-photo parameters. The module docstring and function docstring say incomplete runs are refused. "Incomplete" there means missing shots, which is honest but ambiguous. The pose prior for those photos still uses the out-of-tolerance reported angle. Recommendation: either refuse, or put an explicit per-photo flag such as `angle_within_tolerance: false` next to the prior. PL-0530 must check `turntable_sync.status`.

### P3-4 Pose prior uses a caller-supplied target height, not the planned look direction
`station_package.py:248-251` rebuilds the camera orientation by looking at `(0, 0, target_height_mm)`, which the caller supplies separately from the plan (`ProductEnvelope.target_height_mm`, rig_kinematics.py:145-146). If the two disagree, the prior's viewing direction differs from the planned head tilt, and nothing reports it. The prior is also silently omitted when `target_height_mm` is None and a pose is given. Suggestion: derive the target from the plan, or check `forward()` against the look-at direction. Math check: `_look_at_pose` (lines 139-154) gives a right-handed OpenCV frame (x = z x up, y = z x x; det +1 verified for side and top-down cases). `virtual_camera_to_world` direction is correct (probe above).

### P3-5 Missing negative-path tests
The following codes have no test: `capture_id_invalid`, `photo_does_not_match_shot`, `pose_does_not_match_shot`, `photo_file_missing` (for example a phone-remote photo with `path=None`), `image_format_unsupported`, `pixel_dimensions_unknown`, `platform_invalid`, `ios_version_required`. The Swift parity test (test_station_package.py:169-189) parses Swift source with a regex and builds the sample from the same key set, so it is close to tautological. It does guard key-set drift, so it is acceptable as a mirror check only.

### P3-6 Minor
- `_MEDIA` includes `.heic` (line 46), but `image_size` cannot read HEIC, so a HEIC photo always fails with `pixel_dimensions_unknown`. Either drop `.heic` or note that it is unsupported.
- `image_size`: a JPEG with 0xFF fill bytes before a marker is misparsed (marker 0xFF read as a segment). This is rare for camera output and fails closed (None leads to a refusal).
- `_measurement` silently truncates a non-integer ISO or Kelvin value with `int(value)` (line 134). Use round, or refuse it.

## Honesty and authority checks (OK)
- `source_evidence.provenance` is `synthetic-station-run` when any photo is synthetic, and station.json has `synthetic: true`.
- Priors are labelled `units: mm_unverified` and `authority: PRIOR_FROM_PLANNED_KINEMATICS`. station.json has `authority_class: STATION_RUN_RECORD` and `scan_master_replaced: false`. The turntable sync carries `DEVICE_REPORTED_ANGLES_NOT_OBSERVED_GEOMETRY` and `PENDING_TURNTABLE_CALIBRATION`.
- No capture setting is invented: missing values are `not_recorded`, and supplied ones are `source: operator`. Pixel size and orientation come from header bytes (`derived`).
- The As-built claim that `calibration-profile.schema.json` has no platform field is verified (only `iphone-main-camera-calibration.schema.json:23` has `platform const iOS`). EXIF and the camera calibration profile are honestly deferred.
- Determinism: the same records produce byte-identical packages (test plus `write_packscan` canonical output). Refusals happen before any file is written (test asserts no `x.packscan` exists).
- Path safety: image_path is `images/{seq:04d}_{label}{suffix}`, built from the recipe label and a whitelisted suffix, and it satisfies the photo-metadata `image_path` pattern. `original_filename` comes from the hot-folder listing name (no separators), but it is not schema-checked; P2-1 covers that.

## Disposition
PASS_WITH_FOLLOWUPS. PL-0529 may be accepted as a software-only writer once P2-1 and P2-2 are fixed, or explicitly carried as follow-ups before PL-0530 consumes station packages. No physical, camera or calibration claim is made or implied.
