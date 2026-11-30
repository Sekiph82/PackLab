from __future__ import annotations

import math
import xml.etree.ElementTree as ET

import pytest

from packlab_core.sleeve_label import (
    SleeveLabelError,
    SleeveSpec,
    SleeveStation,
    design_sleeve,
    ellipse_perimeter,
    perimeter_at,
    sleeve_dieline_svg,
    stations_from_mesh,
    stations_from_points,
)

BODY = math.pi * 62.0  # 62 mm round body
NECK = math.pi * 28.0
STATIONS = (
    SleeveStation(0.0, BODY),
    SleeveStation(120.0, BODY),
    SleeveStation(150.0, NECK),
    SleeveStation(170.0, NECK),
)


def _spec(**overrides: object) -> SleeveSpec:
    values: dict[str, object] = {
        "stations": STATIONS,
        "bottom_mm": 10.0,
        "top_mm": 160.0,
        "film_td_shrink_max_pct": 70.0,
    }
    values.update(overrides)
    return SleeveSpec(**values)  # type: ignore[arg-type]


def test_body_and_neck_sleeve_numbers() -> None:
    design = design_sleeve(_spec())
    circumference = BODY * 1.03
    assert design.circumference_mm == pytest.approx(circumference, abs=1e-3)
    assert design.layflat_width_mm == pytest.approx(circumference / 2, abs=1e-3)
    assert design.print_width_mm == pytest.approx(circumference + 8.0, abs=1e-3)
    assert design.height_mm == 150.0
    neck_shrink = 100 * (1 - NECK / circumference)
    assert design.max_required_shrink_pct == pytest.approx(neck_shrink, abs=0.01)
    assert design.feasible  # 56.2 % needed, 65 % available after the margin
    # the band from the shoulder up shrinks more than 30 %: artwork there distorts
    assert design.high_distortion_bands
    start, end = design.high_distortion_bands[0]
    assert 120.0 - 10.0 < start <= 150.0 - 10.0 and end == 150.0
    data = design.as_dict()
    assert data["print_ready"] is False and data["artwork_predistortion_applied"] is False


def test_film_without_enough_shrink_is_refused_as_infeasible() -> None:
    assert not design_sleeve(_spec(film_td_shrink_max_pct=50.0)).feasible
    body_only = design_sleeve(_spec(top_mm=115.0, film_td_shrink_max_pct=20.0))
    assert body_only.feasible and body_only.max_required_shrink_pct == pytest.approx(
        100 * (1 - 1 / 1.03), abs=0.01
    )
    assert body_only.high_distortion_bands == ()


def test_interpolation_and_revision_identity() -> None:
    assert perimeter_at(STATIONS, 135.0) == pytest.approx((BODY + NECK) / 2)
    assert design_sleeve(_spec()).revision_id == design_sleeve(_spec()).revision_id
    assert (
        design_sleeve(_spec()).revision_id != design_sleeve(_spec(seam_overlap_mm=6.0)).revision_id
    )


def test_convex_hull_perimeters_from_points_ignore_concavities() -> None:
    ring = []
    for i in range(360):
        a = math.radians(i)
        r = 31.0 if i % 90 else 20.0  # four notches pointing inwards: the film bridges them
        ring += [(r * math.cos(a), r * math.sin(a), z) for z in (50.0, 50.2)]
    stations = stations_from_points(ring, [50.0, 99.0])
    assert len(stations) == 1  # no points near 99 mm
    assert stations[0].perimeter_mm == pytest.approx(2 * math.pi * 31.0, rel=0.002)


def test_ellipse_perimeter() -> None:
    assert ellipse_perimeter(62.0, 62.0) == pytest.approx(BODY, rel=1e-12)
    a, b = 61.6 / 2, 34.4 / 2
    n = 200_000
    numeric = sum(
        math.hypot(
            a * (math.cos(2 * math.pi * (i + 1) / n) - math.cos(2 * math.pi * i / n)),
            b * (math.sin(2 * math.pi * (i + 1) / n) - math.sin(2 * math.pi * i / n)),
        )
        for i in range(n)
    )
    assert ellipse_perimeter(61.6, 34.4) == pytest.approx(numeric, rel=1e-6)


def test_svg_has_outline_seam_and_one_line_per_band() -> None:
    design = design_sleeve(_spec())
    root = ET.fromstring(sleeve_dieline_svg(design))
    ns = "{http://www.w3.org/2000/svg}"
    assert root.get("width", "").endswith("mm")
    assert len(root.findall(f"{ns}rect")) == 2
    assert len(root.findall(f"{ns}line")) == len(design.bands)
    assert design.revision_id in (root.findtext(f"{ns}desc") or "")


@pytest.mark.parametrize(
    "overrides",
    [
        {"stations": STATIONS[:1]},
        {"stations": (STATIONS[1], STATIONS[0])},
        {"top_mm": 5.0},
        {"top_mm": 200.0},
        {"film_td_shrink_max_pct": 0.0},
        {"seam_overlap_mm": True},
        {"clearance_pct": float("nan")},
    ],
)
def test_invalid_specs_are_refused(overrides: dict[str, object]) -> None:
    with pytest.raises(SleeveLabelError):
        _spec(**overrides)


def test_mesh_sections_of_a_cylinder() -> None:
    n, r = 64, 31.0
    vertices = [
        (r * math.cos(2 * math.pi * i / n), r * math.sin(2 * math.pi * i / n), z)
        for z in (0.0, 100.0)
        for i in range(n)
    ]
    triangles = []
    for i in range(n):
        j = (i + 1) % n
        triangles += [(i, j, n + i), (j, n + j, n + i)]
    stations = stations_from_mesh(vertices, triangles, [10.0, 50.0, 150.0])
    assert [s.height_mm for s in stations] == [10.0, 50.0]
    polygon = 2 * n * r * math.sin(math.pi / n)
    assert stations[0].perimeter_mm == pytest.approx(polygon, rel=1e-9)
