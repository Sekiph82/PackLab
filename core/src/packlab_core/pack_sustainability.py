"""Per-pack component declarations and sustainability figures (PL-0499, PL-0500).

Each component carries its engineering material fields, whether it touches the product, and a
declared mass with the source of that mass. The pack figures (pack-to-product ratio, material
mass split, mass-weighted recycled content) are arithmetic on those declarations; they are
never more certain than their weakest input, so any estimated mass marks the result ESTIMATE.
Chemical compatibility with the product is FormuLab's, not decided here. A recyclability
class (PL-0522) is whatever the engineer declares for the pack; it is never inferred from the
materials here and is not a certification.
"""

from __future__ import annotations

import hashlib
import json
import math
import unicodedata
from dataclasses import dataclass
from enum import StrEnum

PACK_SUSTAINABILITY_CONTRACT = "packlab.pack-sustainability.v1"


class PackSustainabilityError(ValueError):
    pass


def _is_number(value: object) -> bool:
    return not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value)


class MaterialFamily(StrEnum):
    HDPE = "HDPE"
    LDPE = "LDPE"
    PP = "PP"
    PET = "PET"
    PS = "PS"
    PVC = "PVC"
    OTHER_PLASTIC = "OTHER_PLASTIC"
    CORRUGATED_BOARD = "CORRUGATED_BOARD"
    PAPERBOARD = "PAPERBOARD"
    PAPER = "PAPER"
    GLASS = "GLASS"
    ALUMINIUM = "ALUMINIUM"
    STEEL = "STEEL"
    OTHER = "OTHER"


class MassSource(StrEnum):
    WEIGHED = "WEIGHED"  # on a scale, by a person
    SUPPLIER_DECLARED = "SUPPLIER_DECLARED"
    ESTIMATED = "ESTIMATED"  # e.g. from design geometry and an assumed density


@dataclass(frozen=True, slots=True)
class PackComponent:
    component_id: str
    name: str
    material_family: MaterialFamily
    mass_g: float
    mass_source: MassSource
    product_contact: bool
    material_code: str | None = None  # ERP material code once the crosswalk exists (PL-0508)
    material_grade: str | None = None
    colour: str | None = None
    recycled_content_pct: float | None = None  # declared; None = not declared
    units_per_pack: int = 1

    def __post_init__(self) -> None:
        for text in (self.component_id, self.name):
            if not isinstance(text, str) or not text.strip():
                raise PackSustainabilityError("component_id_and_name_required")
        if type(self.product_contact) is not bool:
            raise PackSustainabilityError("product_contact_must_be_true_or_false")
        try:
            object.__setattr__(self, "material_family", MaterialFamily(self.material_family))
        except ValueError as exc:
            raise PackSustainabilityError("unknown_material_family") from exc
        try:
            object.__setattr__(self, "mass_source", MassSource(self.mass_source))
        except ValueError as exc:
            raise PackSustainabilityError("unknown_mass_source") from exc
        if not (_is_number(self.mass_g) and self.mass_g > 0.0):
            raise PackSustainabilityError("mass_must_be_positive")
        if type(self.units_per_pack) is not int or self.units_per_pack < 1:
            raise PackSustainabilityError("units_per_pack_must_be_positive")
        pct = self.recycled_content_pct
        if pct is not None and not (_is_number(pct) and 0.0 <= pct <= 100.0):
            raise PackSustainabilityError("recycled_content_out_of_range")

    def as_dict(self) -> dict[str, object]:
        return {
            "component_id": self.component_id,
            "name": self.name,
            "material_family": str(self.material_family),
            "material_code": self.material_code,
            "material_grade": self.material_grade,
            "colour": self.colour,
            "mass_g": float(self.mass_g),
            "mass_source": str(self.mass_source),
            "product_contact": self.product_contact,
            "recycled_content_pct": None
            if self.recycled_content_pct is None
            else float(self.recycled_content_pct),
            "units_per_pack": self.units_per_pack,
        }


def pack_sustainability(
    components: list[PackComponent],
    product_net_mass_g: float,
    *,
    recyclability_class: str | None = None,
) -> dict[str, object]:
    """Figures for one sales pack holding ``product_net_mass_g`` of product.

    ``recyclability_class`` is the declared class for the whole pack (free text, 1..40
    characters after stripping, e.g. ``"HDPE-2"``); omitted, the figures carry no class.
    """
    if recyclability_class is not None:
        if not isinstance(recyclability_class, str):
            raise PackSustainabilityError("recyclability_class_must_be_text")
        recyclability_class = recyclability_class.strip()
        if not 1 <= len(recyclability_class) <= 40:
            raise PackSustainabilityError("recyclability_class_must_be_1_to_40_characters")
        if any(unicodedata.category(ch) == "Cc" for ch in recyclability_class):
            raise PackSustainabilityError("recyclability_class_must_be_printable_text")
    if not components:
        raise PackSustainabilityError("components_required")
    if len({c.component_id.strip() for c in components}) != len(components):
        raise PackSustainabilityError("duplicate_component_id")
    if not (_is_number(product_net_mass_g) and product_net_mass_g > 0.0):
        raise PackSustainabilityError("product_mass_must_be_positive")

    masses = {c.component_id: c.mass_g * c.units_per_pack for c in components}
    total = sum(masses.values())
    split: dict[str, float] = {}
    for c in components:
        family = str(c.material_family)
        split[family] = split.get(family, 0.0) + masses[c.component_id]
    declared = [c for c in components if c.recycled_content_pct is not None]
    declared_mass = sum(masses[c.component_id] for c in declared)
    recycled_mass = sum(
        masses[c.component_id] * (c.recycled_content_pct or 0.0) / 100.0 for c in declared
    )
    estimated = sorted(c.component_id for c in components if c.mass_source == MassSource.ESTIMATED)
    result: dict[str, object] = {
        "contract": PACK_SUSTAINABILITY_CONTRACT,
        "components": [c.as_dict() for c in components],
        "product_net_mass_g": float(product_net_mass_g),
        "pack_mass_g": round(total, 3),
        "pack_to_product_ratio": round(total / product_net_mass_g, 5),
        "material_mass_g": {k: round(v, 3) for k, v in sorted(split.items())},
        "material_mass_share_pct": {k: round(100 * v / total, 2) for k, v in sorted(split.items())},
        "recycled_content_pct_of_declared_mass": None
        if declared_mass == 0
        else round(100 * recycled_mass / declared_mass, 2),
        "recycled_content_declaration_coverage_pct": round(100 * declared_mass / total, 2),
        "recycled_mass_g_declared": round(recycled_mass, 3),
        "product_contact_components": sorted(
            c.component_id for c in components if c.product_contact
        ),
        "estimated_mass_components": estimated,
        "figure_status": "ESTIMATE" if estimated else "DECLARED",
        "note": "Arithmetic on declared inputs; not an LCA, EPR filing or certified claim.",
    }
    if recyclability_class is not None:  # absent when undeclared: earlier revision ids hold
        result["recyclability_class"] = recyclability_class
    result["revision_id"] = (
        "pack-sustainability:"
        + hashlib.sha256(
            json.dumps(result, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
        ).hexdigest()
    )
    return result


def erp_sustainability(figures: dict[str, object]) -> dict[str, object]:
    """The ``sustainability`` argument of ``erp_contract.spec_content`` from these figures.

    Recycled content goes out only when every gram of the pack is declared: the declared-mass
    percentage would overstate the pack when undeclared components exist, so it is then omitted
    (the contract key is optional). Estimated masses are refused; a release is not an estimate.
    A declared recyclability class is passed through as declared.
    """
    if figures.get("contract") != PACK_SUSTAINABILITY_CONTRACT:
        raise PackSustainabilityError("not_pack_sustainability_figures")
    if figures["figure_status"] != "DECLARED":
        raise PackSustainabilityError("estimated_mass_not_releasable")
    out: dict[str, object] = {"mass_per_pack_g": figures["pack_mass_g"]}
    # Every component, not the rounded coverage figure: 99.996 % would round to 100.
    components = figures["components"]
    assert isinstance(components, list)
    if all(c["recycled_content_pct"] is not None for c in components):
        out["recycled_content_percent"] = figures["recycled_content_pct_of_declared_mass"]
    if "recyclability_class" in figures:
        out["recyclability_class"] = figures["recyclability_class"]
    return out


__all__ = [
    "PACK_SUSTAINABILITY_CONTRACT",
    "MassSource",
    "MaterialFamily",
    "PackComponent",
    "PackSustainabilityError",
    "erp_sustainability",
    "pack_sustainability",
]
