"""Interior of a bottle or jar without a caliper, from a kitchen scale (PL-0488).

Two weighings and the exact outer solid give the interior:

* water fill: (brim-full mass - empty mass) / water density = inner volume;
* empty mass / material density = wall material volume; spread over the outer surface it
  is the mean wall thickness;
* cross-check: the outer solid (closed at the brim) holds the material and the cavity, so
  outer volume - material volume must match the water volume; a larger mismatch is a
  warning (a part not brim full, a cap, label or water left on, or the outer model size
  is off). The wall is a few % of the cavity, so a wrong material barely moves this check
  but scales the wall thickness directly (1 / density).

The mean wall spreads the material over the outer surface, so it reads slightly thin
(about 2 % on a 1 mm jar of 30 mm radius): it is an average, not a local wall.
The outer solid must be the body without its closure, closed at the brim; the caller
passes the mouth disc as ``opening_area_mm2``.

Everything here is DERIVED from owner inputs and a METRIC_UNVERIFIED outer model; it is
never measured interior geometry and never physical validation.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass

METHOD = "kitchen_scale_water_fill_mean_wall_v1"
# g/cm3 at room temperature; owner picks one, or enters their own.
MATERIAL_DENSITY_G_CM3 = {"PET": 1.38, "HDPE": 0.95, "PP": 0.90}
WATER_DENSITY_G_ML = 0.998  # about 20 deg C
MAX_MISMATCH = 0.05  # cavity from the outer model vs the water volume


class WeighingInteriorError(ValueError):
    """Typed refusal; ``code`` is stable, the message owner-readable."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code


@dataclass(frozen=True, slots=True)
class WeighingInterior:
    inner_volume_ml: float  # from the water fill
    material_volume_cm3: float
    mean_wall_thickness_mm: float
    cavity_from_outer_ml: float  # outer solid volume - material volume
    mismatch: float  # (cavity_from_outer - water) / water
    warnings: tuple[str, ...]
    inputs: dict[str, object]

    def as_dict(self, **context: object) -> dict[str, object]:
        """``context`` (e.g. the Design Model revision) is part of the hashed record."""
        record: dict[str, object] = {
            **context,
            "method": METHOD,
            "provenance": "DERIVED_FROM_OWNER_WEIGHING",
            "outer_model_scale_state": "METRIC_UNVERIFIED",
            "physical_accuracy_validation_status": "DEFERRED_OWNER_VALIDATION",
            "inputs": self.inputs,
            "inner_volume_ml": round(self.inner_volume_ml, 3),
            "material_volume_cm3": round(self.material_volume_cm3, 4),
            "mean_wall_thickness_mm": round(self.mean_wall_thickness_mm, 4),
            "cavity_from_outer_ml": round(self.cavity_from_outer_ml, 3),
            "mismatch": round(self.mismatch, 5),
            "warnings": list(self.warnings),
        }
        record["record_sha256"] = hashlib.sha256(
            json.dumps(record, sort_keys=True).encode()
        ).hexdigest()
        return record


def interior_from_weighing(
    *,
    outer_volume_mm3: float,
    outer_area_mm2: float,
    empty_mass_g: float,
    filled_mass_g: float,
    material: str,
    density_g_cm3: float | None = None,
    opening_area_mm2: float = 0.0,
) -> WeighingInterior:
    """``material`` names a density in ``MATERIAL_DENSITY_G_CM3`` unless ``density_g_cm3``
    (the owner's own value) is given; the outer values come from the closed Design Model.
    ``opening_area_mm2``: the disc that closes the mouth in the outer solid; it is not wall,
    so it is left out of the area the material is spread over."""
    values = {
        "outer_volume_mm3": outer_volume_mm3,
        "outer_area_mm2": outer_area_mm2,
        "empty_mass_g": empty_mass_g,
        "filled_mass_g": filled_mass_g,
        "density_g_cm3": 1.0 if density_g_cm3 is None else density_g_cm3,
        "opening_area_mm2": 1.0 if opening_area_mm2 == 0 else opening_area_mm2,
    }
    for name, value in values.items():
        if (
            not isinstance(value, (int, float))
            or isinstance(value, bool)
            or not math.isfinite(value)
            or not value > 0
        ):
            raise WeighingInteriorError("input_not_positive", f"{name} must be a number above 0")
    if not isinstance(material, str):
        raise WeighingInteriorError("material_unknown", "the material must be a name")
    density = (
        density_g_cm3
        if density_g_cm3 is not None
        else MATERIAL_DENSITY_G_CM3.get(material.strip().upper())
    )
    if density is None:
        raise WeighingInteriorError(
            "material_unknown",
            f"no density for {material!r}; pick PET, HDPE or PP or enter the density",
        )
    if not 0.5 <= density <= 3.0:
        raise WeighingInteriorError("density_out_of_range", "density must be 0.5-3.0 g/cm3")
    if filled_mass_g <= empty_mass_g:
        raise WeighingInteriorError(
            "fill_not_heavier", "the water-filled mass must be above the empty mass"
        )
    water_ml = (filled_mass_g - empty_mass_g) / WATER_DENSITY_G_ML
    material_cm3 = empty_mass_g / density
    if material_cm3 * 1000.0 >= outer_volume_mm3:
        raise WeighingInteriorError(
            "material_exceeds_outer",
            "the empty part weighs more than its outer model could hold in this material; "
            "check the material, the mass and the Design Model size",
        )
    if not 0.0 <= opening_area_mm2 < outer_area_mm2:
        raise WeighingInteriorError(
            "opening_out_of_range", "the mouth area must be 0 up to the outer area"
        )
    thickness = material_cm3 * 1000.0 / (outer_area_mm2 - opening_area_mm2)
    cavity_ml = (outer_volume_mm3 - material_cm3 * 1000.0) / 1000.0
    mismatch = (cavity_ml - water_ml) / water_ml
    warnings = []
    if abs(mismatch) > MAX_MISMATCH:
        warnings.append(
            f"the outer model holds {cavity_ml:.1f} ml besides the wall but the water fill "
            f"gave {water_ml:.1f} ml ({mismatch:+.1%}); check that the part was brim full and "
            "empty (no cap, label or water left) and the Design Model size"
        )
    inputs: dict[str, object] = {
        "empty_mass_g": empty_mass_g,
        "filled_mass_g": filled_mass_g,
        "material": material,
        "density_g_cm3": density,
        "density_source": "owner" if density_g_cm3 is not None else "standard_table",
        "water_density_g_ml": WATER_DENSITY_G_ML,
        "outer_volume_mm3": round(outer_volume_mm3, 3),
        "outer_area_mm2": round(outer_area_mm2, 3),
        "opening_area_mm2": round(opening_area_mm2, 3),
    }
    return WeighingInterior(
        water_ml, material_cm3, thickness, cavity_ml, mismatch, tuple(warnings), inputs
    )
