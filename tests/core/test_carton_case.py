from __future__ import annotations

import math
import xml.etree.ElementTree as ET

import pytest

from packlab_core.carton_case import (
    DESIGN_DISCLAIMER,
    CartonCaseError,
    CartonCaseSpec,
    carton_dieline_dxf,
    carton_dieline_svg,
    design_carton_case,
)


def _spec(**overrides: object) -> CartonCaseSpec:
    values: dict[str, object] = {
        "product_length_mm": 62.0,
        "product_width_mm": 62.0,
        "product_height_mm": 173.0,
        "count_length": 4,
        "count_width": 3,
        "clearance_mm": 2.0,
        "board_caliper_mm": 4.0,
        "glue_tab_mm": 35.0,
        "board_grammage_gsm": 500.0,
        "edge_crush_kn_per_m": 7.0,
    }
    values.update(overrides)
    return CartonCaseSpec(**values)  # type: ignore[arg-type]


def test_inside_outside_and_blank_sizes_follow_the_declared_inputs() -> None:
    design = design_carton_case(_spec())
    assert design.units_per_case == 12
    assert design.inside_mm == (250.0, 188.0, 175.0)
    assert design.outside_mm == (258.0, 196.0, 191.0)
    # blank: tab 35 + 2*(254) + 2*(192) = 927; height: 2 * 96 flaps + 183 body = 375
    assert design.blank_mm == (927.0, 375.0)
    # area: full rectangle minus glue-tab corners, slot area and the off-tab flap strips
    flap, body, slot = 96.0, 183.0, 4.0
    taper = 35.0
    tab_area = (body + (body - 2 * taper)) / 2 * 35.0
    panels = (927.0 - 35.0) * (2 * flap + body) - 3 * 2 * flap * slot
    assert design.blank_area_m2 == pytest.approx((tab_area + panels) / 1e6, abs=1e-6)
    assert design.blank_mass_g == pytest.approx(design.blank_area_m2 * 500.0, abs=0.1)


def test_cut_outline_is_closed_and_creases_lie_inside_the_blank() -> None:
    design = design_carton_case(_spec())
    starts = [a for a, _ in design.cut_lines]
    ends = [b for _, b in design.cut_lines]
    assert sorted(starts) == sorted(ends)  # every vertex has one in and one out edge
    w, h = design.blank_mm
    for a, b in design.crease_lines:
        for x, y in (a, b):
            assert 0.0 <= x <= w and 0.0 <= y <= h
    # four vertical creases (glue score + three panel folds), four panels x two flap folds
    vertical = [s for s in design.crease_lines if s[0][0] == s[1][0]]
    assert len(vertical) == 4
    assert len(design.crease_lines) - len(vertical) == 8


def test_mckee_estimate_and_flags_are_honest() -> None:
    design = design_carton_case(_spec())
    perimeter_m = 2 * (0.258 + 0.196)
    expected = 5.874 * 7000.0 * math.sqrt(0.004 * perimeter_m)
    assert design.box_compression_n == pytest.approx(round(expected), abs=1.0)
    data = design.as_dict()
    assert data["manufacturing_authorized"] is False
    assert data["print_ready"] is False
    assert data["supplier_confirmation_required"] is True
    bare = design_carton_case(_spec(board_grammage_gsm=None, edge_crush_kn_per_m=None))
    assert bare.blank_mass_g is None and bare.box_compression_n is None


def test_revision_is_deterministic_and_input_sensitive() -> None:
    assert design_carton_case(_spec()).revision_id == design_carton_case(_spec()).revision_id
    assert (
        design_carton_case(_spec()).revision_id
        != design_carton_case(_spec(clearance_mm=3.0)).revision_id
    )


def test_integer_and_float_inputs_give_the_same_revision() -> None:
    as_int = design_carton_case(_spec(product_length_mm=62, board_grammage_gsm=500))
    assert as_int.revision_id == design_carton_case(_spec()).revision_id


def test_svg_and_dxf_carry_every_line_in_millimetres() -> None:
    design = design_carton_case(_spec())
    root = ET.fromstring(carton_dieline_svg(design))
    ns = "{http://www.w3.org/2000/svg}"
    assert root.get("width", "").endswith("mm")
    cut = root.find(f"{ns}g[@id='cut']")
    crease = root.find(f"{ns}g[@id='crease']")
    assert cut is not None and len(cut) == len(design.cut_lines)
    assert crease is not None and len(crease) == len(design.crease_lines)
    assert design.revision_id in (root.findtext(f"{ns}desc") or "")
    dxf = carton_dieline_dxf(design).decode("ascii").split("\r\n")
    assert dxf.count("LINE") == len(design.cut_lines) + len(design.crease_lines)
    assert dxf[-2] == "EOF"
    assert dxf[0] == "999" and design.revision_id in dxf[1]
    assert dxf[2:4] == ["999", "print_ready=false scale_state=METRIC_UNVERIFIED"]


def test_exported_files_say_print_ready_false_and_carry_a_10_mm_scale_mark() -> None:
    design = design_carton_case(_spec())
    root = ET.fromstring(carton_dieline_svg(design))
    ns = "{http://www.w3.org/2000/svg}"
    assert root.get("data-print-ready") == "false"
    assert root.get("data-scale-state") == "METRIC_UNVERIFIED"
    # same spellings as the as_dict record and the label dieline contract's scale layer
    assert root.get("data-coordinate-unit") == design.as_dict()["coordinate_unit"]
    assert root.get("data-carton-revision-id") == design.revision_id
    layer = root.find(f"{ns}g[@id='scale-verification-layer']")
    assert layer is not None and layer.get("data-layer") == "SCALE_VERIFICATION"
    assert layer.get("data-coordinate-unit") == "mm_unverified"
    assert layer.get("data-known-spacing-mm-unverified") == "10"
    disclosed = root.findtext(f"{ns}desc") or ""
    assert "flute direction, print side" in disclosed and "flute direction" in DESIGN_DISCLAIMER
    numbers = [float(v) for v in layer[0].get("d", "").split() if v not in ("M", "L")]
    xs, ys = numbers[0::2], numbers[1::2]
    assert max(xs) - min(xs) == pytest.approx(10.0)  # the known 10 mm
    m, (_, h) = 10.0, design.blank_mm
    # below the blank's lowest line (y = h + m) and above the footer text (baseline h + 2m + 5)
    assert h + m < min(ys) and max(ys) < h + 2 * m + 5 - 3.5


@pytest.mark.parametrize(
    "overrides",
    [
        {"product_length_mm": 0.0},
        {"count_width": 0},
        {"clearance_mm": -1.0},
        {"board_caliper_mm": 0.1},
        {"glue_tab_mm": 5.0},
        {"board_grammage_gsm": -1.0},
        {"product_height_mm": float("nan")},
        {"count_length": True},
        {"glue_tab_mm": 150.0},
    ],
)
def test_invalid_inputs_are_refused(overrides: dict[str, object]) -> None:
    with pytest.raises(CartonCaseError):
        _spec(**overrides)


def _segments_cross(a: tuple, b: tuple) -> bool:
    (p1, p2), (p3, p4) = a, b

    def orient(p: tuple, q: tuple, r: tuple) -> float:
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])

    d1, d2 = orient(p3, p4, p1), orient(p3, p4, p2)
    d3, d4 = orient(p1, p2, p3), orient(p1, p2, p4)
    return d1 * d2 < 0 and d3 * d4 < 0


@pytest.mark.parametrize(
    "overrides",
    [
        {},
        {"product_length_mm": 62.0, "product_width_mm": 200.0, "count_length": 1},
        {
            "product_length_mm": 1.0,
            "product_width_mm": 1.0,
            "product_height_mm": 1.0,
            "count_length": 1,
            "count_width": 1,
            "glue_tab_mm": 3.0,
            "board_caliper_mm": 1.0,
        },
        {"board_caliper_mm": 20.0, "glue_tab_mm": 60.0},
        {"count_layers": 3},
    ],
)
def test_outline_never_crosses_itself_and_flaps_never_collide(overrides: dict) -> None:
    design = design_carton_case(_spec(**overrides))
    length, width, depth = design.inside_mm
    assert length >= width  # FEFCO: L is the longer side
    flap = (design.blank_mm[1] - (depth + 2 * design.spec.board_caliper_mm)) / 2
    assert flap * 2 <= width + design.spec.board_caliper_mm + 1e-9  # inner flaps meet at most
    cuts = design.cut_lines
    for i, a in enumerate(cuts):
        for b in cuts[i + 1 :]:
            assert not _segments_cross(a, b)
        for c in design.crease_lines:
            assert not _segments_cross(a, c)


def test_wide_layout_is_swapped_so_length_is_the_longer_side() -> None:
    wide = design_carton_case(
        _spec(product_length_mm=62.0, product_width_mm=200.0, count_length=1, count_width=3)
    )
    assert wide.inside_mm == (602.0, 64.0, 175.0)


def test_layers_stack_in_depth() -> None:
    assert design_carton_case(_spec(count_layers=2)).inside_mm[2] == 2 * 173.0 + 2.0


def test_svg_flips_y_so_the_bottom_flaps_are_drawn_at_the_bottom() -> None:
    design = design_carton_case(_spec())
    root = ET.fromstring(carton_dieline_svg(design))
    cut = root.find("{http://www.w3.org/2000/svg}g[@id='cut']")
    assert cut is not None
    first = cut[0]  # (tab, flap) -> (tab, 0): goes down in the blank, so y grows in SVG
    assert float(first.get("y2", "0")) > float(first.get("y1", "0"))
