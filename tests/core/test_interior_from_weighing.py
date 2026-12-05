"""PL-0488: interior from two kitchen-scale weighings on synthetic shells of known size.

The shells are exact numbers (a straight jar with a 1 mm wall), not physical validation."""

from __future__ import annotations

import math

import pytest
from test_cad_label_surface_analysis import _box

from packlab_core.cad_adapter import cad_shape_top_cap_area, cad_shape_volume_and_area
from packlab_core.interior_from_weighing import (
    MATERIAL_DENSITY_G_CM3,
    WATER_DENSITY_G_ML,
    WeighingInteriorError,
    interior_from_weighing,
)

# open jar: outer radius 30, height 100, 1 mm side wall and 1 mm bottom, open top
OUTER_V = math.pi * 30**2 * 100
OPENING = math.pi * 30**2  # the brim disc closing the outer solid
OUTER_A = 2 * math.pi * 30 * 100 + 2 * OPENING
CAVITY = math.pi * 29**2 * 99
MATERIAL = OUTER_V - CAVITY  # mm3
WALL_AREA = OUTER_A - OPENING


def _weigh(material: str = "HDPE") -> tuple[float, float]:
    empty = MATERIAL / 1000.0 * MATERIAL_DENSITY_G_CM3[material]
    return empty, empty + CAVITY / 1000.0 * WATER_DENSITY_G_ML


def test_known_jar_gives_water_volume_wall_and_a_consistent_cavity() -> None:
    empty, filled = _weigh()
    result = interior_from_weighing(
        outer_volume_mm3=OUTER_V,
        outer_area_mm2=OUTER_A,
        empty_mass_g=empty,
        filled_mass_g=filled,
        material="HDPE",
        opening_area_mm2=OPENING,
    )
    assert result.inner_volume_ml == pytest.approx(CAVITY / 1000.0, rel=1e-9)
    assert result.cavity_from_outer_ml == pytest.approx(CAVITY / 1000.0, rel=1e-9)
    assert result.mean_wall_thickness_mm == pytest.approx(MATERIAL / WALL_AREA, rel=1e-9)
    assert 0.9 < result.mean_wall_thickness_mm < 1.1  # 1 mm wall, corners counted once
    assert result.warnings == ()
    record = result.as_dict()
    assert record["provenance"] == "DERIVED_FROM_OWNER_WEIGHING"
    assert record["outer_model_scale_state"] == "METRIC_UNVERIFIED"
    assert WATER_DENSITY_G_ML == 0.998  # about 20 deg C (pinned, the fixture uses it too)
    assert record["inputs"]["density_source"] == "standard_table"


def test_a_part_not_brim_full_is_flagged_and_an_own_density_is_recorded() -> None:
    empty, filled = _weigh("PET")
    short = interior_from_weighing(  # filled to 90 %: the cavity does not match the model
        outer_volume_mm3=OUTER_V,
        outer_area_mm2=OUTER_A,
        empty_mass_g=empty,
        filled_mass_g=empty + 0.9 * (filled - empty),
        material="PET",
        opening_area_mm2=OPENING,
    )
    assert short.mismatch == pytest.approx(1 / 0.9 - 1, rel=1e-6)
    assert short.warnings and "brim full" in short.warnings[0]
    over = interior_from_weighing(  # outer model 10 % too big: the cavity exceeds the water
        outer_volume_mm3=OUTER_V * 1.1,
        outer_area_mm2=OUTER_A,
        empty_mass_g=empty,
        filled_mass_g=filled,
        material="pet",  # names are not case-sensitive
        opening_area_mm2=OPENING,
    )
    assert over.mismatch > 0.05 and over.warnings
    under = interior_from_weighing(
        outer_volume_mm3=OUTER_V * 0.9,
        outer_area_mm2=OUTER_A,
        empty_mass_g=empty,
        filled_mass_g=filled,
        material="PET",
        opening_area_mm2=OPENING,
    )
    assert under.mismatch < -0.05 and under.warnings  # abs(): too small is flagged too
    own = interior_from_weighing(
        outer_volume_mm3=OUTER_V,
        outer_area_mm2=OUTER_A,
        empty_mass_g=empty,
        filled_mass_g=filled,
        material="PET (own)",
        density_g_cm3=1.38,
        opening_area_mm2=OPENING,
    )
    assert own.warnings == () and own.as_dict()["inputs"]["density_source"] == "owner"


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"filled_mass_g": 10.0}, "fill_not_heavier"),
        ({"empty_mass_g": 0.0}, "input_not_positive"),
        ({"material": "glass"}, "material_unknown"),
        ({"density_g_cm3": 9.0}, "density_out_of_range"),
        ({"empty_mass_g": 500.0, "filled_mass_g": 900.0}, "material_exceeds_outer"),
        ({"opening_area_mm2": OUTER_A}, "opening_out_of_range"),
        ({"filled_mass_g": math.inf}, "input_not_positive"),
        ({"outer_area_mm2": math.inf}, "input_not_positive"),
        ({"empty_mass_g": math.nan}, "input_not_positive"),
        ({"density_g_cm3": True}, "input_not_positive"),
        ({"density_g_cm3": "1.38"}, "input_not_positive"),
        ({"opening_area_mm2": -1.0}, "input_not_positive"),
        ({"material": 3}, "material_unknown"),
    ],
)
def test_refusals_are_typed(change, code) -> None:
    empty, filled = _weigh()
    arguments = {
        "outer_volume_mm3": OUTER_V,
        "outer_area_mm2": OUTER_A,
        "empty_mass_g": empty,
        "filled_mass_g": filled,
        "material": "HDPE",
        **change,
    }
    with pytest.raises(WeighingInteriorError) as refused:
        interior_from_weighing(**arguments)
    assert refused.value.code == code


def test_outer_volume_and_area_come_from_the_exact_brep() -> None:
    _model, brep = _box(label="weighing")
    volume, area = cad_shape_volume_and_area(brep.shape_handle)
    assert volume == pytest.approx(10 * 20 * 30, rel=1e-9)
    assert area == pytest.approx(2 * (10 * 20 + 10 * 30 + 20 * 30), rel=1e-9)
    assert cad_shape_top_cap_area(brep.shape_handle) == pytest.approx(10 * 20, rel=1e-9)


def test_the_mouth_disc_is_the_flat_top_only() -> None:
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCone, BRepPrimAPI_MakeCylinder
    from test_cad_label_surface_analysis import _from_shape

    _model, cylinder = _from_shape(BRepPrimAPI_MakeCylinder(5.0, 20.0).Shape(), label="mouth")
    assert cad_shape_top_cap_area(cylinder.shape_handle) == pytest.approx(25 * math.pi, rel=1e-9)
    _model, cone = _from_shape(BRepPrimAPI_MakeCone(5.0, 0.0, 20.0).Shape(), label="apex")
    assert cad_shape_top_cap_area(cone.shape_handle) == 0.0  # a pointed top has no mouth disc
