"""PL-0525: elevation-angle capture recipe for the automated capture station.

Contract ``packlab.multi-ring-capture-recipe.v2``. The v1 contract in
``multi_ring_capture_recipe`` (ring heights as fractions of the object height) is unchanged;
v2 states each ring as a camera elevation angle above the platter plane, which is what a jib
and pan/tilt head are driven to.

Owner recipe (2026-12-14): rings at 10, 20, 30, 40 and 50 degrees, 16 platter stops of 22.5
degrees in each ring, then one top-down (90 degree) shot: 81 shots. The same recipe serves the
iPhone and a dedicated camera; only the trigger differs (PL-0528).

Shot order follows the phone's strict-order rule (PL-0481): ring by ring from the lowest
elevation up; within a ring the platter turns clockwise seen from above (PackScan
``clockwise_from_reference``) from the start angle, so gear backlash is taken up the same way
at every stop; the top-down shot comes last. Every angle is a planned target, not an observed
one; nothing here controls hardware or carries measurement or Scan Master authority.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass

STATION_RECIPE_CONTRACT = "packlab.multi-ring-capture-recipe.v2"
ANGLE_CONVENTION = "clockwise_from_reference"
OWNER_ELEVATIONS_DEG: tuple[float, ...] = (10.0, 20.0, 30.0, 40.0, 50.0)
OWNER_STOPS_PER_RING = 16
TOP_DOWN_ELEVATION_DEG = 90.0
_MAX_RINGS = 12
_MAX_STOPS = 128
# Lowest and highest ring elevation a jib can reasonably hold; the top-down shot is separate.
_MIN_RING_DEG = 1.0
_MAX_RING_DEG = 80.0


class StationRecipeError(ValueError):
    """Raised when a station recipe is outside its safe contract."""


@dataclass(frozen=True, slots=True)
class StationShot:
    shot_id: str
    ordinal: int  # 0-based capture order
    ring_index: int  # 0-based; the top-down shot has ring_index == number of rings
    stop_index: int  # 0-based platter stop within the ring; 0 for the top-down shot
    elevation_deg: float
    platter_deg: float  # clockwise_from_reference, [0, 360)
    top_down: bool = False

    @property
    def label(self) -> str:
        if self.top_down:
            return "top"
        return f"e{self.elevation_deg:g}-s{self.stop_index + 1:02d}"

    def as_dict(self) -> dict[str, object]:
        return {
            "shot_id": self.shot_id,
            "ordinal": self.ordinal,
            "label": self.label,
            "ring_index": self.ring_index,
            "stop_index": self.stop_index,
            "planned_elevation_degrees": self.elevation_deg,
            "planned_platter_degrees": self.platter_deg,
            "top_down": self.top_down,
            "angle_status": "PLANNED_NOT_OBSERVED",
            "capture_status": "NOT_CAPTURED",
        }


@dataclass(frozen=True, slots=True)
class StationRecipe:
    recipe_id: str
    elevations_deg: tuple[float, ...]
    stops_per_ring: int
    top_down: bool = True
    start_platter_deg: float = 0.0

    def __post_init__(self) -> None:
        if not isinstance(self.elevations_deg, tuple):
            raise StationRecipeError("ring_elevations_not_a_tuple")
        if not 1 <= len(self.elevations_deg) <= _MAX_RINGS:
            raise StationRecipeError("ring_count_out_of_bounds")
        normalized: list[float] = []
        for value in self.elevations_deg:
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
                or not _MIN_RING_DEG <= value <= _MAX_RING_DEG
            ):
                raise StationRecipeError("ring_elevation_invalid")
            normalized.append(float(value))
        if any(left >= right for left, right in zip(normalized, normalized[1:], strict=False)):
            raise StationRecipeError("ring_elevations_not_strictly_increasing")
        object.__setattr__(self, "elevations_deg", tuple(normalized))
        if (
            isinstance(self.stops_per_ring, bool)
            or not isinstance(self.stops_per_ring, int)
            or not 3 <= self.stops_per_ring <= _MAX_STOPS
        ):
            raise StationRecipeError("stops_per_ring_out_of_bounds")
        if not isinstance(self.top_down, bool):
            raise StationRecipeError("top_down_invalid")
        start = self.start_platter_deg
        if (
            isinstance(start, bool)
            or not isinstance(start, (int, float))
            or not math.isfinite(start)
        ):
            raise StationRecipeError("start_platter_angle_invalid")
        object.__setattr__(self, "start_platter_deg", _wrap(start))
        if self.recipe_id != "station-recipe:" + _digest(self._identity()):
            raise StationRecipeError("recipe_identity_mismatch")

    @classmethod
    def create(
        cls,
        elevations_deg: tuple[float, ...] = OWNER_ELEVATIONS_DEG,
        stops_per_ring: int = OWNER_STOPS_PER_RING,
        *,
        top_down: bool = True,
        start_platter_deg: float = 0.0,
    ) -> StationRecipe:
        if (
            isinstance(start_platter_deg, bool)
            or not isinstance(start_platter_deg, (int, float))
            or not math.isfinite(start_platter_deg)
        ):
            raise StationRecipeError("start_platter_angle_invalid")
        if not isinstance(elevations_deg, tuple):
            raise StationRecipeError("ring_elevations_not_a_tuple")
        start = _wrap(start_platter_deg)
        identity = {
            "contract": STATION_RECIPE_CONTRACT,
            "elevations_deg": [
                float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else v
                for v in elevations_deg
            ],
            "stops_per_ring": stops_per_ring,
            "top_down": top_down,
            "start_platter_deg": start,
            "angle_convention": ANGLE_CONVENTION,
        }
        try:
            recipe_id = "station-recipe:" + _digest(identity)
        except (TypeError, ValueError):  # NaN or non-JSON values: let validation name them
            recipe_id = "station-recipe:invalid"
        return cls(
            recipe_id,
            elevations_deg,
            stops_per_ring,
            top_down,
            start,
        )

    def _identity(self) -> dict[str, object]:
        return {
            "contract": STATION_RECIPE_CONTRACT,
            "elevations_deg": list(self.elevations_deg),
            "stops_per_ring": self.stops_per_ring,
            "top_down": self.top_down,
            "start_platter_deg": self.start_platter_deg,
            "angle_convention": ANGLE_CONVENTION,
        }

    @property
    def platter_step_deg(self) -> float:
        return 360.0 / self.stops_per_ring

    @property
    def shot_count(self) -> int:
        return len(self.elevations_deg) * self.stops_per_ring + (1 if self.top_down else 0)

    def shots(self) -> tuple[StationShot, ...]:
        shots: list[StationShot] = []

        def add(ring: int, stop: int, elevation: float, platter: float, top: bool) -> None:
            ordinal = len(shots)
            digest = hashlib.sha256(
                f"{self.recipe_id}:{ordinal}:{ring}:{stop}".encode("ascii")
            ).hexdigest()
            shots.append(
                StationShot("station-shot:" + digest, ordinal, ring, stop, elevation, platter, top)
            )

        for ring, elevation in enumerate(self.elevations_deg):
            for stop in range(self.stops_per_ring):
                platter = _wrap(round(self.start_platter_deg + stop * self.platter_step_deg, 9))
                add(ring, stop, elevation, platter, False)
        if self.top_down:
            add(
                len(self.elevations_deg),
                0,
                TOP_DOWN_ELEVATION_DEG,
                _wrap(round(self.start_platter_deg, 9)),
                True,
            )
        return tuple(shots)

    def as_dict(self) -> dict[str, object]:
        return {
            **self._identity(),
            "recipe_id": self.recipe_id,
            "platter_step_deg": self.platter_step_deg,
            "shot_count": self.shot_count,
            "shots": [shot.as_dict() for shot in self.shots()],
            "authority_class": "PLANNED_CAPTURE_RECIPE",
            "physical_angles_observed": False,
            "capture_performed": False,
            "calibration_performed": False,
            "hardware_control_performed": False,
            "scan_master_replaced": False,
        }


def owner_recipe() -> StationRecipe:
    """The owner's 81-shot recipe: 5 rings (10-50 deg) x 16 platter stops + 1 top-down."""
    return StationRecipe.create()


def _wrap(angle: float) -> float:
    """Angle in [0, 360): float modulo can return 360.0 for tiny negatives."""
    value = float(angle) % 360.0
    return 0.0 if value >= 360.0 else value


def _digest(value: object) -> str:
    canonical = json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    )
    return hashlib.sha256(canonical.encode("ascii")).hexdigest()


__all__ = [
    "ANGLE_CONVENTION",
    "OWNER_ELEVATIONS_DEG",
    "OWNER_STOPS_PER_RING",
    "STATION_RECIPE_CONTRACT",
    "TOP_DOWN_ELEVATION_DEG",
    "StationRecipe",
    "StationRecipeError",
    "StationShot",
    "owner_recipe",
]
