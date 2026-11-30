from __future__ import annotations

import pytest

from packlab_core.pack_sustainability import (
    MassSource,
    MaterialFamily,
    PackComponent,
    PackSustainabilityError,
    pack_sustainability,
)


def _bottle_pack(body_source: MassSource = MassSource.WEIGHED) -> list[PackComponent]:
    return [
        PackComponent(
            "body",
            "1 L bottle",
            MaterialFamily.HDPE,
            42.0,
            body_source,
            True,
            material_code="HDPE-NAT",
            recycled_content_pct=30.0,
        ),
        PackComponent("cap", "flip-top cap", MaterialFamily.PP, 4.0, MassSource.WEIGHED, True),
        PackComponent(
            "label",
            "wrap label",
            MaterialFamily.PAPER,
            2.0,
            MassSource.SUPPLIER_DECLARED,
            False,
            recycled_content_pct=0.0,
        ),
    ]


def test_figures_from_declared_masses() -> None:
    result = pack_sustainability(_bottle_pack(), product_net_mass_g=1000.0)
    assert result["pack_mass_g"] == 48.0
    assert result["pack_to_product_ratio"] == 0.048
    assert result["material_mass_g"] == {"HDPE": 42.0, "PAPER": 2.0, "PP": 4.0}
    assert result["material_mass_share_pct"] == {"HDPE": 87.5, "PAPER": 4.17, "PP": 8.33}
    # recycled: 42*0.3 + 2*0 = 12.6 g over 44 g declared; cap undeclared
    assert result["recycled_mass_g_declared"] == 12.6
    assert result["recycled_content_pct_of_declared_mass"] == 28.64
    assert result["recycled_content_declaration_coverage_pct"] == 91.67
    assert result["product_contact_components"] == ["body", "cap"]
    assert result["figure_status"] == "DECLARED"


def test_any_estimated_mass_marks_the_result_estimate() -> None:
    result = pack_sustainability(_bottle_pack(MassSource.ESTIMATED), 1000.0)
    assert result["figure_status"] == "ESTIMATE"
    assert result["estimated_mass_components"] == ["body"]


def test_units_per_pack_multiply_and_revision_is_stable() -> None:
    pack = [
        PackComponent(
            "sachet",
            "sachet",
            MaterialFamily.LDPE,
            1.5,
            MassSource.WEIGHED,
            True,
            units_per_pack=10,
        )
    ]
    a = pack_sustainability(pack, 200.0)
    assert a["pack_mass_g"] == 15.0 and a["recycled_content_pct_of_declared_mass"] is None
    assert a["revision_id"] == pack_sustainability(pack, 200.0)["revision_id"]
    assert a["revision_id"] != pack_sustainability(pack, 201.0)["revision_id"]


@pytest.mark.parametrize(
    "kwargs",
    [
        {"mass_g": 0.0},
        {"mass_g": float("inf")},
        {"recycled_content_pct": 101.0},
        {"units_per_pack": 0},
        {"component_id": " "},
        {"material_family": "UNOBTAINIUM"},
        {"mass_source": "GUESSED"},
        {"product_contact": "no"},
        {"name": 5},
    ],
)
def test_bad_components_are_refused(kwargs: dict[str, object]) -> None:
    values: dict[str, object] = {
        "component_id": "c",
        "name": "n",
        "material_family": MaterialFamily.PET,
        "mass_g": 1.0,
        "mass_source": MassSource.WEIGHED,
        "product_contact": True,
    }
    values.update(kwargs)
    with pytest.raises(PackSustainabilityError):
        PackComponent(**values)  # type: ignore[arg-type]


def test_pack_level_refusals() -> None:
    with pytest.raises(PackSustainabilityError):
        pack_sustainability([], 1.0)
    with pytest.raises(PackSustainabilityError):
        pack_sustainability(_bottle_pack(), 0.0)
    with pytest.raises(PackSustainabilityError):
        pack_sustainability(_bottle_pack() + _bottle_pack()[:1], 1.0)


def test_plain_strings_are_converted_to_the_enums() -> None:
    part = PackComponent("c", "n", "PET", 1.0, "ESTIMATED", False)  # type: ignore[arg-type]
    assert part.material_family is MaterialFamily.PET and part.mass_source is MassSource.ESTIMATED
    assert pack_sustainability([part], 10.0)["figure_status"] == "ESTIMATE"
