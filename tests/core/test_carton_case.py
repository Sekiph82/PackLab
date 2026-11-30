from __future__ import annotations

import math
import xml.etree.ElementTree as ET

import pytest

from packlab_core.carton_case import (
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
    ],
)
def test_invalid_inputs_are_refused(overrides: dict[str, object]) -> None:
    with pytest.raises(CartonCaseError):
        _spec(**overrides)
