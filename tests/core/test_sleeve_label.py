from __future__ import annotations

import json
import math
import xml.etree.ElementTree as ET

import pytest

from packlab_core.sleeve_label import (
    SleeveLabelError,
    SleeveSource,
    SleeveSpec,
    SleeveStation,
    design_sleeve,
    ellipse_perimeter,
    perimeter_at,
    sleeve_dieline_svg,
    sleeve_record_json,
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
SOURCE = SleeveSource("design-model:abc", "d" * 64, "cad-preview:def")


def _spec(**overrides: object) -> SleeveSpec:
    values: dict[str, object] = {
        "stations": STATIONS,
        "source": SOURCE,
        "bottom_mm": 10.0,
        "top_mm": 160.0,
        "film_capacity_pct": 70.0,
    }
    values.update(overrides)
    return SleeveSpec(**values)  # type: ignore[arg-type]


def test_shrink_sleeve_body_and_neck_numbers() -> None:
    design = design_sleeve(_spec())
    circumference = BODY * 1.03
    assert design.circumference_mm == pytest.approx(circumference, abs=1e-3)
    assert design.layflat_width_mm == pytest.approx(circumference / 2, abs=1e-3)
    assert design.print_width_mm == pytest.approx(circumference + 8.0, abs=1e-3)
    assert design.height_mm == 150.0
    neck_shrink = 100 * (1 - NECK / circumference)
    assert design.max_required_pct == pytest.approx(neck_shrink, abs=0.01)
    assert design.film_capacity_with_reserve_pct == 65.0
    assert design.feasible and design.usable  # 56.2 % needed, 65 % available
    start, end = design.high_distortion_bands[0]
    assert start == 110.0 and end == 150.0  # from the last band under 30 % to the top
    data = design.as_dict()
    assert data["print_ready"] is False and data["artwork_predistortion_applied"] is False
    spec = data["spec"]
    assert isinstance(spec, dict)
    assert spec["source"]["design_model_revision_id"] == "design-model:abc"
    assert data["coordinate_unit"] == "mm_unverified"


def test_film_capacity_and_reserve_decide_feasibility() -> None:
    assert not design_sleeve(_spec(film_capacity_pct=50.0)).feasible
    assert not design_sleeve(_spec(film_capacity_pct=60.0)).feasible  # 56.2 > 60 - 5
    assert design_sleeve(_spec(film_capacity_pct=60.0, reserve_pct=0.0)).feasible
    body_only = design_sleeve(_spec(top_mm=115.0, film_capacity_pct=20.0))
    assert body_only.feasible and body_only.max_required_pct == pytest.approx(
        100 * (1 - 1 / 1.03), abs=0.01
    )
    assert body_only.high_distortion_bands == ()


def test_shrink_tube_must_pass_a_wider_part_above_it() -> None:
    # a sleeve on a narrow lower part below a wider top cannot be slid on from the top
    wide_top = (
        SleeveStation(0.0, NECK),
        SleeveStation(60.0, NECK),
        SleeveStation(80.0, BODY),
        SleeveStation(100.0, BODY),
    )
    design = design_sleeve(_spec(stations=wide_top, bottom_mm=5.0, top_mm=55.0))
    assert design.feasible and not design.usable
    assert design.obstructions_mm[0] > 60.0


def test_stretch_sleeve_grips_the_narrowest_section() -> None:
    taper = (SleeveStation(0.0, 200.0), SleeveStation(100.0, 210.0))
    design = design_sleeve(
        _spec(
            stations=taper,
            bottom_mm=0.0,
            top_mm=100.0,
            kind="stretch",
            film_capacity_pct=30.0,
            clearance_pct=5.0,  # minimum hold stretch
        )
    )
    circumference = 200.0 / 1.05
    assert design.circumference_mm == pytest.approx(circumference, abs=1e-3)
    assert design.bands[0].required_pct == pytest.approx(5.0, abs=0.01)
    assert design.max_required_pct == pytest.approx(100 * (210 / circumference - 1), abs=0.01)
    assert design.feasible and design.obstructions_mm == ()
    assert not design_sleeve(
        _spec(stations=taper, bottom_mm=0.0, top_mm=100.0, kind="stretch", film_capacity_pct=12.0)
    ).feasible


def test_interpolation_and_revision_identity() -> None:
    assert perimeter_at(STATIONS, 135.0) == pytest.approx((BODY + NECK) / 2)
    base = design_sleeve(_spec()).revision_id
    assert base == design_sleeve(_spec()).revision_id
    assert base != design_sleeve(_spec(seam_overlap_mm=6.0)).revision_id
    other = SleeveSource("design-model:other", "d" * 64, "cad-preview:def")
    assert base != design_sleeve(_spec(source=other)).revision_id


def test_convex_hull_perimeters_from_points_ignore_concavities() -> None:
    ring = []
    for i in range(360):
        a = math.radians(i)
        r = 31.0 if i % 90 else 20.0  # four notches pointing inwards: the film bridges them
        ring += [(r * math.cos(a), r * math.sin(a), z) for z in (50.0, 50.2)]
    stations = stations_from_points(ring, [50.0, 99.0])
    assert len(stations) == 1  # no points near 99 mm
    assert stations[0].perimeter_mm == pytest.approx(2 * math.pi * 31.0, rel=0.002)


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
    with pytest.raises(SleeveLabelError, match="triangle_index"):
        stations_from_mesh(vertices, [(0, 1, 999)], [10.0])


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


def test_svg_and_json_carry_the_source_and_every_flag() -> None:
    fine = tuple(SleeveStation(float(z), BODY if z <= 120 else NECK) for z in range(0, 121))
    fine += (SleeveStation(150.0, NECK), SleeveStation(170.0, NECK))
    design = design_sleeve(_spec(stations=fine))
    root = ET.fromstring(sleeve_dieline_svg(design))
    ns = "{http://www.w3.org/2000/svg}"
    assert root.get("width", "").endswith("mm")
    lines = root.findall(f"{ns}line")
    assert 2 <= len(lines) <= design.height_mm / 10 + 2  # a mark every 10 mm, not every band
    desc = root.findtext(f"{ns}desc") or ""
    assert design.revision_id in desc and "design-model:abc" in desc
    record = json.loads(sleeve_record_json(design))
    assert record["print_ready"] is False and record["manufacturing_authorized"] is False
    assert record["not_modelled"]


@pytest.mark.parametrize(
    "overrides",
    [
        {"stations": STATIONS[:1]},
        {"stations": (STATIONS[1], STATIONS[0])},
        {"top_mm": 5.0},
        {"top_mm": 200.0},
        {"film_capacity_pct": 0.0},
        {"seam_overlap_mm": True},
        {"clearance_pct": float("nan")},
        {"kind": "wrap"},
    ],
)
def test_invalid_specs_are_refused(overrides: dict[str, object]) -> None:
    with pytest.raises(SleeveLabelError):
        _spec(**overrides)


def test_a_source_is_required() -> None:
    with pytest.raises(SleeveLabelError, match="source_required"):
        SleeveSource("", "d" * 64, "x")


def test_stretch_tube_must_get_over_a_wider_part_above_it() -> None:
    body = math.pi * 62.0
    ring = body * 1.15
    stations = (
        SleeveStation(0.0, body),
        SleeveStation(100.0, body),
        SleeveStation(110.0, ring),
        SleeveStation(120.0, ring),
    )
    tight = _spec(
        stations=stations, bottom_mm=0.0, top_mm=100.0, kind="stretch", film_capacity_pct=15.0
    )
    design = design_sleeve(tight)
    assert design.feasible and not design.usable  # 18.4 % needed to pass the ring
    roomy = design_sleeve(
        _spec(
            stations=stations, bottom_mm=0.0, top_mm=100.0, kind="stretch", film_capacity_pct=30.0
        )
    )
    assert roomy.usable


def test_stretch_needs_some_hold() -> None:
    with pytest.raises(SleeveLabelError, match="hold_stretch"):
        _spec(kind="stretch", clearance_pct=0.0)


def test_stretch_reserve_counts_at_the_wider_part_above() -> None:
    body = math.pi * 62.0
    stations = (
        SleeveStation(0.0, body),
        SleeveStation(100.0, body),
        SleeveStation(110.0, body * 1.12),
        SleeveStation(120.0, body * 1.12),
    )

    def stretch(reserve: float) -> object:
        return design_sleeve(
            _spec(
                stations=stations,
                bottom_mm=0.0,
                top_mm=100.0,
                kind="stretch",
                clearance_pct=5.0,
                film_capacity_pct=22.0,
                reserve_pct=reserve,
            )
        )

    # 1.12 x 1.05 - 1 = 17.6 % to pass the ring: 22 - 5 = 17 % is not enough, 22 % is
    assert stretch(5.0).obstructions_mm and not stretch(5.0).usable
    assert stretch(0.0).usable


def test_svg_carries_the_label_dieline_contract_markers_and_the_json_names_it() -> None:
    import hashlib

    design = design_sleeve(_spec())
    svg = sleeve_dieline_svg(design)
    root = ET.fromstring(svg)
    assert root.get("data-coordinate-unit") == "mm_unverified"
    assert root.get("data-scale-state") == "METRIC_UNVERIFIED"
    assert root.get("data-sleeve-revision-id") == design.revision_id
    assert root.get("data-source-design-model-revision-id") == "design-model:abc"
    assert root.get("data-source-design-document-sha256") == "d" * 64
    assert root.get("data-source-geometry-revision-id") == "cad-preview:def"
    ns = "{http://www.w3.org/2000/svg}"
    layer = root.find(f"{ns}g[@data-layer='SCALE_VERIFICATION']")
    assert layer is not None and layer.get("data-known-spacing-mm-unverified") == "10"
    mark = layer.find(f"{ns}path").get("d").split()
    assert float(mark[mark.index("L", 6) + 1]) - float(mark[1]) == pytest.approx(10.0)
    record = json.loads(sleeve_record_json(design))
    assert record["svg_sha256"] == hashlib.sha256(svg).hexdigest()
    assert record["scale_state"] == "METRIC_UNVERIFIED"
    assert any(item.startswith("bleed") for item in record["not_modelled"])
