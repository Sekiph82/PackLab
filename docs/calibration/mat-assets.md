# PackLab printable calibration mats

The source assets are vector SVG files with millimetre viewBox coordinates:

- `assets/calibration/a4-packlab-calibration-mat.svg` — page `210 x 297 mm`,
  marker side `40 mm`, marker-centre reference distances `150 x 207 mm`.
- `assets/calibration/a3-packlab-calibration-mat.svg` — page `297 x 420 mm`,
  marker side `40 mm`, marker-centre reference distances `237 x 330 mm`.

Both use the selected `DICT_APRILTAG_36h11` family and IDs `0..3`, which are
inside PackLab's active reserved range. The source metadata attributes are
machine-checked by `tests/calibration/test_calibration_mats.py`.

## Printing and physical verification

Print the SVG at exactly 100% / actual size. Disable “fit to page”, “scale to
media”, auto-rotation that changes the page, and any printer-driver scaling.
The black 100 mm nominal reference bar is an operator verification aid: after
printing, measure it and the labeled marker dimensions with a ruler or caliper
and record the result using the later pre-use verification procedure. The
nominal SVG dimensions alone do not establish printer accuracy, camera
accuracy, scale accuracy, or physical acceptance.

The four black/white marker matrices are deterministic vector encodings of
IDs 0, 1, 2, and 3 in `DICT_APRILTAG_36h11`; their known square geometry is
40 mm in the source coordinate system. No physical mat has been printed or
verified by this builder pass.


## Encoding correction history

- Source version `1.0.0` had a malformed ID 2 marker in both A4 and A3 assets: the third-row rightmost 5 x 5 mm border cell was missing.
- Source version `1.0.1` restores that required black border cell.
- Static regression now checks all four full 8 x 8 `DICT_APRILTAG_36h11` bitmaps, not only page/marker dimensions.
- Any physical print made from v1.0.0 is dimensionally measurable but is not accepted for the four-marker PackLab capture contract; reprint from v1.0.1.

## Getting the mat and checking a photo (PL-0501)

- Studio: Measure & Design, "Save printable mat (A4 SVG)…" writes this versioned A4 source (the frozen build bundles `assets/calibration`).
- CLI: `python -m packlab_core.calibration.mat_photo_check --export-mat mat.svg [--mat a3]` writes the source; `python -m packlab_core.calibration.mat_photo_check PHOTO --spacing-x-mm X --spacing-y-mm Y --marker-side-mm S` detects the four markers in one photo, fits the mat-mm to pixel homography and reports corner residual (mm), mm per pixel at the mat centre and the ruler print gate (`check_printed_mat_spacing`).
- The report is always `METRIC_UNVERIFIED` / `PHYSICAL_EVIDENCE_PENDING`. A photo cannot see uniform or anisotropic print scaling, and the homography absorbs most of a single misplaced marker (only above about 4 mm on A4). The owner ruler record, the pre-use verification and the PL-0068/PL-0220 caliper benchmark stay the only physical evidence.
- Tests (`tests/calibration/test_mat_photo_check.py`) use seeded synthetic renders of the real SVG with known homographies; they check the software math only.
