from __future__ import annotations

import json
from pathlib import Path

import jsonschema
import pytest

from packlab_core import erp_contract as ec
from packlab_core.erp_contract import SpecDimension, spec_content
from packlab_core.pack_sustainability import (
    MassSource,
    MaterialFamily,
    PackComponent,
    PackSustainabilityError,
    erp_sustainability,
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
        {"recycled_content_pct": -1.0},
        {"recycled_content_pct": "30"},
        {"recycled_content_pct": True},
        {"mass_g": "1.0"},
        {"mass_g": True},
        {"mass_g": None},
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
    for product_mass in ("1000", True, None):
        with pytest.raises(PackSustainabilityError):
            pack_sustainability(_bottle_pack(), product_mass)  # type: ignore[arg-type]
    spaced = PackComponent(" cap ", "cap", MaterialFamily.PP, 1.0, MassSource.WEIGHED, True)
    with pytest.raises(PackSustainabilityError, match="duplicate_component_id"):
        pack_sustainability([*_bottle_pack(), spaced], 1.0)


def _spec_sustainability(mapped: dict[str, object]) -> object:
    content = spec_content(
        company_id="00000000-0000-4000-8000-000000000001",
        packaging_item={"id": "00000000-0000-4000-8000-000000000004", "code": "PK-BOTTLE"},
        asset_id="bottle_1l",
        revision_id="bottle:" + "a" * 64,
        packlab_family="CARTON",
        dimensions=[SpecDimension("height", 200.0, "measured", "metric_verified", 0.5, 0.5)],
        sustainability=mapped,
    )
    return content["sustainability"]


def test_erp_mapping_omits_recycled_content_below_full_coverage() -> None:
    # cap undeclared: 28.64 % of declared mass must not go out as the pack's recycled content
    mapped = erp_sustainability(pack_sustainability(_bottle_pack(), 1000.0))
    assert mapped == {"mass_per_pack_g": 48.0}
    assert _spec_sustainability(mapped) == {"mass_per_pack": {"value": "48", "unit": "g"}}


def test_erp_mapping_passes_recycled_content_at_full_coverage() -> None:
    pack = _bottle_pack()
    pack[1] = PackComponent(
        "cap", "cap", MaterialFamily.PP, 4.0, MassSource.WEIGHED, True, recycled_content_pct=0.0
    )
    mapped = erp_sustainability(pack_sustainability(pack, 1000.0))
    assert mapped == {"mass_per_pack_g": 48.0, "recycled_content_percent": 26.25}  # 12.6 / 48
    block = _spec_sustainability(mapped)
    assert isinstance(block, dict) and block["recycled_content_percent"] == "26.25"
    # an undeclared 1 mg part rounds coverage to 100.0 but is still undeclared
    speck = PackComponent("speck", "liner", MaterialFamily.PP, 0.001, MassSource.WEIGHED, False)
    figures = pack_sustainability([*pack, speck], 1000.0)
    assert figures["recycled_content_declaration_coverage_pct"] == 100.0
    assert "recycled_content_percent" not in erp_sustainability(figures)


def test_erp_mapping_refuses_estimates_and_foreign_dicts() -> None:
    with pytest.raises(PackSustainabilityError, match="estimated_mass_not_releasable"):
        erp_sustainability(pack_sustainability(_bottle_pack(MassSource.ESTIMATED), 1000.0))
    with pytest.raises(PackSustainabilityError, match="not_pack_sustainability_figures"):
        erp_sustainability({"pack_mass_g": 1.0})


def test_plain_strings_are_converted_to_the_enums() -> None:
    part = PackComponent("c", "n", "PET", 1.0, "ESTIMATED", False)  # type: ignore[arg-type]
    assert part.material_family is MaterialFamily.PET and part.mass_source is MassSource.ESTIMATED
    assert pack_sustainability([part], 10.0)["figure_status"] == "ESTIMATE"


def test_declared_recyclability_class_is_carried_into_a_schema_valid_release() -> None:
    figures = pack_sustainability(_bottle_pack(), 1000.0, recyclability_class="  HDPE-2 ")
    assert figures["recyclability_class"] == "HDPE-2"
    undeclared = pack_sustainability(_bottle_pack(), 1000.0)
    assert "recyclability_class" not in undeclared  # never inferred from the HDPE body
    assert figures["revision_id"] != undeclared["revision_id"]
    mapped = erp_sustainability(figures)
    assert mapped == {"mass_per_pack_g": 48.0, "recyclability_class": "HDPE-2"}
    assert "recyclability_class" not in erp_sustainability(undeclared)

    content = spec_content(
        company_id="00000000-0000-4000-8000-000000000001",
        packaging_item={"id": "00000000-0000-4000-8000-000000000004", "code": "PK-BOTTLE"},
        asset_id="bottle_1l",
        revision_id="bottle:" + "a" * 64,
        packlab_family="CARTON",
        dimensions=[SpecDimension("height", 200.0, "measured", "metric_verified", 0.5, 0.5)],
        sustainability=mapped,
    )
    assert content["sustainability"]["recyclability_class"] == "HDPE-2"
    approval = {
        "decision": "approved",
        "approver": {
            "user_id": "00000000-0000-4000-8000-000000000102",
            "display_name": "Packaging engineer (synthetic)",
            "role": "packaging_engineer",
        },
        "decided_at": "2026-11-30T09:00:00Z",
        "content_sha256": ec.spec_digest(content),
        "reason": "synthetic test approval",
    }
    message = ec.packaging_spec_release(
        content, approval=approval, released_at="2026-11-30T09:00:00Z"
    )
    schema_path = ec.contract_root(Path(__file__).resolve().parents[2]) / "v1"
    schema = json.loads((schema_path / "povu-contract.schema.json").read_text(encoding="utf-8"))
    validator = jsonschema.Draft202012Validator(
        {**schema, "$ref": "#/$defs/packaging_spec_release"},
        format_checker=jsonschema.FormatChecker(),
    )
    assert list(validator.iter_errors(message)) == []


def test_recyclability_class_of_exactly_40_characters_survives_to_the_spec() -> None:
    figures = pack_sustainability(_bottle_pack(), 1000.0, recyclability_class=" " + "x" * 40 + "\t")
    assert figures["recyclability_class"] == "x" * 40
    mapped = erp_sustainability(figures)
    assert mapped["recyclability_class"] == "x" * 40
    assert _spec_sustainability(mapped) == {
        "mass_per_pack": {"value": "48", "unit": "g"},
        "recyclability_class": "x" * 40,
    }


@pytest.mark.parametrize("value", ["HDPE\n2", "HDPE\x002", "HD\x7fPE", "PP\u00855"])
def test_control_characters_in_recyclability_class_are_refused(value: str) -> None:
    with pytest.raises(PackSustainabilityError, match="must_be_printable_text"):
        pack_sustainability(_bottle_pack(), 1000.0, recyclability_class=value)


@pytest.mark.parametrize("value", ["", "   ", "x" * 41, 2, True])
def test_bad_recyclability_class_is_refused(value: object) -> None:
    with pytest.raises(PackSustainabilityError, match="recyclability_class"):
        pack_sustainability(_bottle_pack(), 1000.0, recyclability_class=value)  # type: ignore[arg-type]
