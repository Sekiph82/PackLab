"""PL-0501 single-photo check of a printed PackLab calibration mat (software path only).

Run before a scan session: ``python -m packlab_core.calibration.mat_photo_check PHOTO``.
It detects the four mat markers in one photo, fits the planar mat-mm -> pixel homography
to all 16 marker corners and reports layout consistency (corner residual in mm) and the
local image resolution at the mat. Any uniform, anisotropic or projective print error is
absorbed by that homography and is invisible here, exactly as in the scan path; only the
owner ruler reading of the printed mat (``check_printed_mat_spacing``) can catch it. The
result therefore always stays METRIC_UNVERIFIED / PHYSICAL_EVIDENCE_PENDING.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import numpy as np

from ..print_scale_sensitivity import (
    PHYSICAL_EVIDENCE_PENDING,
    CalibrationMatProfile,
    PrintScaleSensitivityError,
    check_printed_mat_spacing,
    load_calibration_mat_profile,
)
from ..resource_paths import packlab_data_root
from .marker_detection import detect_markers

REPORT_CONTRACT = "packlab.mat-photo-check.v1"
# A corner further than this from the nominal layout means a misprinted/warped/occluded mat;
# equal to the provisional centre-distance print tolerance in pre-use-verification.md.
# ponytail: the 8-DOF homography absorbs most of a single misplaced marker (synthetic A4:
# ~0.28 mm residual per mm shift, so only shifts above ~4 mm trip this); the ruler record is
# the real geometry check, a per-marker pose fit would be the upgrade if that matters.
MAX_CORNER_RESIDUAL_MM = 1.0


def mat_svg_path(size: str = "a4") -> Path:
    """The versioned printable mat source (print at 100 %, never fit to page)."""

    if size not in {"a4", "a3"}:
        raise ValueError("mat size must be a4 or a3")
    return packlab_data_root() / "assets" / "calibration" / f"{size}-packlab-calibration-mat.svg"


def _diagonal_centre(corners: np.ndarray) -> np.ndarray:
    # The diagonals' intersection is the projected square centre under any perspective.
    p, r = corners[0], corners[2] - corners[0]
    q, s = corners[1], corners[3] - corners[1]
    d = q - p
    t = float((d[0] * s[1] - d[1] * s[0]) / (r[0] * s[1] - r[1] * s[0]))
    return p + t * r


def _apply(h: np.ndarray, points: np.ndarray) -> np.ndarray:
    homogeneous = np.c_[points, np.ones(len(points))] @ h.T
    return homogeneous[:, :2] / homogeneous[:, 2:]


def check_mat_photo(
    image: Any,
    profile: CalibrationMatProfile,
    *,
    spacing_x_mm: float | None = None,
    spacing_y_mm: float | None = None,
    marker_side_mm: float | None = None,
) -> dict[str, object]:
    """Detect the mat in one uint8 photo and report layout consistency; never a metric pass."""

    import cv2

    report: dict[str, object] = {
        "contract": REPORT_CONTRACT,
        "mat_id": profile.mat_id,
        "mat_source_version": profile.source_version,
        "mat_source_sha256": profile.source_sha256,
        "metric_status": "METRIC_UNVERIFIED",
        "physical_evidence": PHYSICAL_EVIDENCE_PENDING,
        "print_check": check_printed_mat_spacing(
            profile,
            spacing_x_mm=spacing_x_mm,
            spacing_y_mm=spacing_y_mm,
            marker_side_mm=marker_side_mm,
        ),
    }
    batch = detect_markers(image)
    expected = {marker_id for marker_id, _x, _y in profile.marker_origins_mm}
    found = {item.marker_id: np.asarray(item.corners_px, float) for item in batch.observations}
    report["detected_marker_ids"] = sorted(found)
    report["missing_marker_ids"] = sorted(expected - set(found))
    if batch.status not in {"detected", "no_markers"}:
        report["status"] = "DETECTION_FAILED"
        report["errors"] = list(batch.errors)
        return report
    if expected - set(found):
        report["status"] = "INCOMPLETE"
        return report

    side = profile.marker_side_mm
    origins = {marker_id: np.array([x, y]) for marker_id, x, y in profile.marker_origins_mm}
    square = np.array([[0, 0], [side, 0], [side, side], [0, side]], float)
    ids = sorted(expected)
    centres_mm = np.array([origins[i] + side / 2 for i in ids])
    centres_px = np.array([_diagonal_centre(found[i]) for i in ids])
    coarse, _ = cv2.findHomography(centres_mm, centres_px, 0)
    if coarse is None:
        report["status"] = "DETECTION_FAILED"
        report["errors"] = ["mat_homography_degenerate"]
        return report
    # Detector corner order is image-based, so match each corner to its nearest nominal one.
    nominal: list[np.ndarray] = []
    detected: list[np.ndarray] = []
    inverse = np.linalg.inv(coarse)
    for marker_id in ids:
        nominal_corners = origins[marker_id] + square
        back = _apply(inverse, found[marker_id])
        for point_px, point_mm in zip(found[marker_id], back, strict=True):
            nearest = int(np.argmin(np.linalg.norm(nominal_corners - point_mm, axis=1)))
            nominal.append(nominal_corners[nearest])
            detected.append(point_px)
    fine, _ = cv2.findHomography(np.array(nominal), np.array(detected), 0)
    if fine is None:
        report["status"] = "DETECTION_FAILED"
        report["errors"] = ["mat_homography_degenerate"]
        return report
    residual = np.linalg.norm(
        _apply(np.linalg.inv(fine), np.array(detected)) - np.array(nominal), axis=1
    )
    centre_mm = np.array([[profile.page_width_mm / 2, profile.page_height_mm / 2]])
    # Local px-per-mm Jacobian of the fitted homography at the mat centre (finite difference).
    step = 1.0
    base = _apply(fine, centre_mm)[0]
    jacobian = np.column_stack(
        [
            _apply(fine, centre_mm + [[step, 0.0]])[0] - base,
            _apply(fine, centre_mm + [[0.0, step]])[0] - base,
        ]
    )
    px_per_mm = math.sqrt(abs(float(np.linalg.det(jacobian))))
    residual_max = float(residual.max())
    report.update(
        {
            "status": (
                "LAYOUT_INCONSISTENT"
                if residual_max > MAX_CORNER_RESIDUAL_MM
                else "DETECTED_LAYOUT_CONSISTENT"
            ),
            "corner_residual_rms_mm": float(np.sqrt(np.mean(residual**2))),
            "corner_residual_max_mm": residual_max,
            "max_corner_residual_mm": MAX_CORNER_RESIDUAL_MM,
            "mm_per_px_at_mat_centre": 1.0 / px_per_mm,
            "homography_mm_to_px": fine.tolist(),
            "limits": (
                "Nominal mat geometry only: print scale errors are invisible to a photo; "
                "an owner ruler reading of the printed mat is required and physical accuracy "
                "needs the PL-0068/PL-0220 caliper benchmark."
            ),
        }
    )
    return report


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check one photo of a printed PackLab mat.")
    parser.add_argument("photo", nargs="?", type=Path, help="photo of the printed mat")
    parser.add_argument("--mat", choices=("a4", "a3"), default="a4")
    parser.add_argument("--export-mat", type=Path, help="write the printable mat SVG here")
    parser.add_argument("--spacing-x-mm", type=float, help="ruler: marker centre distance x")
    parser.add_argument("--spacing-y-mm", type=float, help="ruler: marker centre distance y")
    parser.add_argument("--marker-side-mm", type=float, help="ruler: printed marker side")
    args = parser.parse_args(argv)
    source = mat_svg_path(args.mat)
    if args.export_mat is not None:
        args.export_mat.write_bytes(source.read_bytes())
        print(f"wrote {args.export_mat}: print at 100 % (actual size), never fit to page")
    if args.photo is None:
        return 0 if args.export_mat is not None else 2
    import cv2

    image = cv2.imdecode(np.fromfile(str(args.photo), dtype=np.uint8), cv2.IMREAD_GRAYSCALE)
    if image is None:
        print(f"cannot read image {args.photo}", file=sys.stderr)
        return 2
    try:
        report = check_mat_photo(
            image,
            load_calibration_mat_profile(source),
            spacing_x_mm=args.spacing_x_mm,
            spacing_y_mm=args.spacing_y_mm,
            marker_side_mm=args.marker_side_mm,
        )
    except PrintScaleSensitivityError as error:
        print(f"invalid mat or ruler input: {error}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2))
    print_check = report["print_check"]
    rejected = isinstance(print_check, dict) and print_check["status"] == "REJECTED_SCALING"
    return 0 if report["status"] == "DETECTED_LAYOUT_CONSISTENT" and not rejected else 1


if __name__ == "__main__":
    raise SystemExit(main())
