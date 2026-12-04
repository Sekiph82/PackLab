"""PL-0501 mat photo check on seeded synthetic renders of the real SVG (software math only)."""

from __future__ import annotations

import math
import re
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from packlab_core.calibration.mat_photo_check import check_mat_photo, main, mat_svg_path
from packlab_core.print_scale_sensitivity import load_calibration_mat_profile

cv2 = pytest.importorskip("cv2")
PX_PER_MM = 6.0
_CELL = re.compile(r"M([\d.]+),([\d.]+)h([\d.]+)v([\d.]+)")
_RECT = re.compile(
    r'<rect x="([\d.]+)" y="([\d.]+)" width="([\d.]+)" height="([\d.]+)" fill="black"'
)


def _render_mat(svg: Path) -> np.ndarray:
    """Rasterize the mat's black marker cells and bar at PX_PER_MM (text/ticks ignored)."""

    profile = load_calibration_mat_profile(svg)
    text = svg.read_text(encoding="utf-8")
    page = np.full(
        (round(profile.page_height_mm * PX_PER_MM), round(profile.page_width_mm * PX_PER_MM)),
        255,
        np.uint8,
    )
    for x, y, w, h in [*_CELL.findall(text), *_RECT.findall(text)]:
        x0, y0 = round(float(x) * PX_PER_MM), round(float(y) * PX_PER_MM)
        page[y0 : y0 + round(float(h) * PX_PER_MM), x0 : x0 + round(float(w) * PX_PER_MM)] = 0
    return page


def _capture(svg: Path, seed: int, print_scale: float = 1.0) -> tuple[np.ndarray, np.ndarray]:
    """Seeded oblique photo of the mat: returns (image, ground-truth mm->px homography)."""

    rng = np.random.default_rng(seed)
    profile = load_calibration_mat_profile(svg)
    w, h = profile.page_width_mm, profile.page_height_mm
    page_mm = np.float32([[0, 0], [w, 0], [w, h], [0, h]])
    jitter = rng.uniform(-60, 60, (4, 2))
    target = np.float32([[300, 120], [1300, 160], [1420, 1300], [200, 1250]] + jitter)
    truth = cv2.getPerspectiveTransform(page_mm, target)
    to_mm = np.diag([print_scale / PX_PER_MM, print_scale / PX_PER_MM, 1.0])
    image = cv2.warpPerspective(
        _render_mat(svg), truth @ to_mm, (1600, 1400), flags=cv2.INTER_AREA, borderValue=128
    )
    image = cv2.GaussianBlur(image, (3, 3), 0.8)
    noise = rng.normal(0, 3.0, image.shape)
    return np.clip(image + noise, 0, 255).astype(np.uint8), truth


@pytest.mark.parametrize(("size", "seed"), [("a4", 1), ("a4", 7), ("a3", 3)])
def test_synthetic_capture_recovers_known_mat_geometry(size: str, seed: int) -> None:
    svg = mat_svg_path(size)
    image, truth = _capture(svg, seed)
    report = check_mat_photo(image, load_calibration_mat_profile(svg))
    assert report["status"] == "DETECTED_LAYOUT_CONSISTENT", report
    assert report["detected_marker_ids"] == [0, 1, 2, 3]
    assert report["corner_residual_max_mm"] < 0.5
    fitted = np.array(report["homography_mm_to_px"])
    profile = load_calibration_mat_profile(svg)
    w, h = profile.page_width_mm, profile.page_height_mm
    corners = np.array([[0, 0, 1], [w, 0, 1], [w, h, 1], [0, h, 1]], float)
    expected = (corners @ truth.T)[:, :2] / (corners @ truth.T)[:, 2:]
    got = (corners @ fitted.T)[:, :2] / (corners @ fitted.T)[:, 2:]
    assert np.abs(expected - got).max() < 2.0  # px over the whole page
    # Ground-truth mm/px: Jacobian of the true homography at the mat centre.
    cx, cy = w / 2, h / 2
    denominator = truth[2] @ [cx, cy, 1.0]
    u, v = (truth[:2] @ [cx, cy, 1.0]) / denominator
    jacobian = (truth[:2, :2] - np.outer([u, v], truth[2, :2])) / denominator
    true_mm_per_px = 1.0 / math.sqrt(abs(np.linalg.det(jacobian)))
    assert report["mm_per_px_at_mat_centre"] == pytest.approx(true_mm_per_px, rel=1e-2)
    # Synthetic truth checks the math; the result never becomes metric or physical evidence.
    assert report["metric_status"] == "METRIC_UNVERIFIED"
    assert report["physical_evidence"] == "PHYSICAL_EVIDENCE_PENDING"
    assert report["print_check"]["status"] == "OWNER_RULER_MEASUREMENT_REQUIRED"


def test_occluded_marker_is_incomplete_and_ruler_gate_passes_through() -> None:
    svg = mat_svg_path("a4")
    image, truth = _capture(svg, 5)
    centre = truth @ np.array([180.0, 247.0, 1.0])  # marker 3 centre
    u, v = (centre[:2] / centre[2]).astype(int)
    image[v - 150 : v + 150, u - 150 : u + 150] = 200
    report = check_mat_photo(
        image,
        load_calibration_mat_profile(svg),
        spacing_x_mm=150.2,
        spacing_y_mm=205.0,
        marker_side_mm=40.1,
    )
    assert report["status"] == "INCOMPLETE"
    assert report["missing_marker_ids"] == [3]
    assert report["print_check"]["status"] == "REJECTED_SCALING"
    assert report["print_check"]["failed_readings"] == ["spacing_y"]
    assert report["metric_status"] == "METRIC_UNVERIFIED"


def test_uniform_print_scale_error_is_invisible_to_the_photo() -> None:
    """A 3 % fit-to-page print still looks consistent: only the ruler gate can catch it."""

    svg = mat_svg_path("a4")
    image, _truth = _capture(svg, 1, print_scale=0.97)
    report = check_mat_photo(
        image,
        load_calibration_mat_profile(svg),
        spacing_x_mm=145.5,
        spacing_y_mm=200.8,
        marker_side_mm=38.8,
    )
    assert report["status"] == "DETECTED_LAYOUT_CONSISTENT"
    assert report["print_check"]["status"] == "REJECTED_SCALING"


def test_cli_exports_printable_mat_and_checks_a_photo(tmp_path: Path, capsys) -> None:
    exported = tmp_path / "mat.svg"
    assert main(["--export-mat", str(exported)]) == 0
    assert exported.read_bytes() == mat_svg_path("a4").read_bytes()
    photo = tmp_path / "photo.png"
    image, _truth = _capture(mat_svg_path("a4"), 2)
    assert cv2.imwrite(str(photo), image)
    assert main([str(photo)]) == 0
    assert '"metric_status": "METRIC_UNVERIFIED"' in capsys.readouterr().out


def test_misplaced_marker_is_layout_inconsistent() -> None:
    svg = mat_svg_path("a4")
    image, _truth = _capture(svg, 4)
    profile = load_calibration_mat_profile(svg)
    shifted = tuple(
        (i, x + 5.0, y) if i == 3 else (i, x, y) for i, x, y in profile.marker_origins_mm
    )
    report = check_mat_photo(image, replace(profile, marker_origins_mm=shifted))
    assert report["status"] == "LAYOUT_INCONSISTENT"
    assert report["corner_residual_max_mm"] > 1.0


def test_cli_fails_on_rejected_ruler_and_reports_invalid_input(tmp_path: Path, capsys) -> None:
    photo = tmp_path / "photo.png"
    image, _truth = _capture(mat_svg_path("a4"), 2)
    assert cv2.imwrite(str(photo), image)
    ruler = ["--spacing-x-mm", "150.2", "--spacing-y-mm", "205.0", "--marker-side-mm", "40.1"]
    assert main([str(photo), *ruler]) == 1  # layout consistent, but the print is rejected
    assert '"status": "REJECTED_SCALING"' in capsys.readouterr().out
    assert main([str(photo), "--spacing-x-mm=-1"]) == 2
    assert "ruler_spacing_x_mm_invalid" in capsys.readouterr().err
