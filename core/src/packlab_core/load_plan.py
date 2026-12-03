"""Load planning through the single ERP-side optimizer (PL-0513).

PackLab does not solve pallet, container or vehicle loads itself. It turns its shipping case
designs into a request for ERP's shared optimizer (``POST /api/v1/sync/load-plans/solve``,
scope ``load_plan.solve``; PackingSolver with HiGHS, MIT) and reads the answer back. The
answer is a proposal only: ERP keeps the loading and dispatch decision. Axle loads are not
modelled by the optimizer (no vehicle axle data in ERP's fleet register).

The optimizer works in whole millimetres: PackLab rounds case sizes up and load space sizes
down before sending, so a proposed plan never overlaps or overhangs by a rounding remainder.

Weights and stacking limits are what the user declares; a McKee box compression figure from
``carton_case`` is an estimate and is never turned into a stacking limit here.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from .carton_case import CartonCaseDesign

LOAD_PLAN_PATH = "/api/v1/sync/load-plans/solve"
OBJECTIVES = frozenset({"bin_packing", "knapsack"})
ROTATIONS = frozenset({"none", "upright", "any"})
# The optimizer's own limits (fmcg-erp-system services/load-optimizer/app.py, validate()).
MAX_BIN_TYPES, MAX_ITEM_TYPES, MAX_BIN_COPIES, MAX_ITEM_COPIES = 50, 200, 500, 5000
MAX_LENGTH_MM, MAX_WIDTH_HEIGHT_MM, MAX_WEIGHT_KG, MAX_ID_CHARS = 20000, 5000, 60000.0, 80
PROPOSAL_NOTICE = (
    "Proposal from the ERP load optimizer: ERP keeps the loading and dispatch decision. "
    "Axle loads are not checked."
)


class LoadPlanError(ValueError):
    """A request PackLab would not send, or an answer that is not a load plan."""


@dataclass(frozen=True, slots=True)
class LoadSpace:
    """A pallet footprint with its height limit, a container or a vehicle body (inside mm)."""

    id: str
    length_mm: float
    width_mm: float
    height_mm: float
    max_weight_kg: float
    copies: int = 1

    def as_request(self) -> dict[str, Any]:
        _positive(self.length_mm, self.width_mm, self.height_mm, self.max_weight_kg)
        _copies(self.copies, MAX_BIN_COPIES)
        length, width, height = (
            math.floor(v) for v in (self.length_mm, self.width_mm, self.height_mm)
        )  # inside sizes rounded down: never more room than there is
        _sizes(length, width, height)
        return {
            "id": _id(self.id),
            "length_mm": length,
            "width_mm": width,
            "height_mm": height,
            "max_weight_kg": _weight(self.max_weight_kg),
            "copies": self.copies,
        }


@dataclass(frozen=True, slots=True)
class LoadItem:
    """Closed shipping cases of one kind (outside mm, gross kg as declared by the user)."""

    id: str
    length_mm: float
    width_mm: float
    height_mm: float
    weight_kg: float
    copies: int = 1
    rotate: str = "upright"  # cases of upright product stay upright unless the user says so
    max_weight_above_kg: float | None = None

    def as_request(self) -> dict[str, Any]:
        _positive(self.length_mm, self.width_mm, self.height_mm, self.weight_kg)
        _copies(self.copies, MAX_ITEM_COPIES)
        if self.rotate not in ROTATIONS:
            raise LoadPlanError("rotate_must_be_none_upright_or_any")
        length, width, height = (
            math.ceil(v) for v in (self.length_mm, self.width_mm, self.height_mm)
        )  # case sizes rounded up: a plan never overlaps by a rounding remainder
        _sizes(length, width, height)
        item: dict[str, Any] = {
            "id": _id(self.id),
            "length_mm": length,
            "width_mm": width,
            "height_mm": height,
            "weight_kg": _weight(self.weight_kg),
            "copies": self.copies,
            "rotate": self.rotate,
        }
        if self.max_weight_above_kg is not None:
            limit = self.max_weight_above_kg
            number = isinstance(limit, (int, float)) and not isinstance(limit, bool)
            if not (number and math.isfinite(limit) and 0.0 <= limit <= MAX_WEIGHT_KG):
                raise LoadPlanError("max_weight_above_must_be_0_to_60000_kg")
            item["max_weight_above_kg"] = float(limit)
        return item


def case_load_item(
    design: CartonCaseDesign,
    *,
    gross_weight_kg: float,
    copies: int,
    rotate: str = "upright",
    max_weight_above_kg: float | None = None,
) -> LoadItem:
    """Closed cases of a PackLab case design; the id is the design revision."""

    length, width, height = design.outside_mm
    return LoadItem(
        id=design.revision_id,
        length_mm=length,
        width_mm=width,
        height_mm=height,
        weight_kg=gross_weight_kg,
        copies=copies,
        rotate=rotate,
        max_weight_above_kg=max_weight_above_kg,
    )


def load_plan_request(
    spaces: list[LoadSpace],
    items: list[LoadItem],
    *,
    objective: str = "bin_packing",
    time_limit_s: int = 10,
) -> dict[str, Any]:
    if objective not in OBJECTIVES:
        raise LoadPlanError("objective_must_be_bin_packing_or_knapsack")
    if type(time_limit_s) is not int or not 1 <= time_limit_s <= 60:
        raise LoadPlanError("time_limit_must_be_1_to_60_seconds")
    if not spaces or not items:
        raise LoadPlanError("spaces_and_items_required")
    if len(spaces) > MAX_BIN_TYPES or len(items) > MAX_ITEM_TYPES:
        raise LoadPlanError("too_many_space_or_item_types")
    if sum(item.copies for item in items) > MAX_ITEM_COPIES:
        raise LoadPlanError("too_many_item_copies")
    bins = [space.as_request() for space in spaces]
    cases = [item.as_request() for item in items]
    for listed in (bins, cases):
        if len({entry["id"] for entry in listed}) != len(listed):
            raise LoadPlanError("ids_must_be_unique")
    return {"objective": objective, "time_limit_s": time_limit_s, "bins": bins, "items": cases}


@dataclass(frozen=True, slots=True)
class LoadPlan:
    solver: str
    feasible: bool
    optimal: bool
    bins_used: int
    unplaced: dict[str, int]  # item id -> copies the optimizer could not place
    bins: tuple[dict[str, Any], ...]
    notice: str = PROPOSAL_NOTICE

    def placed_copies(self) -> dict[str, int]:
        """Placed cases per item id, over every copy of every used load space."""

        counts: dict[str, int] = {}
        for used in self.bins:
            for placed in used["items"]:
                counts[placed["item_id"]] = counts.get(placed["item_id"], 0) + used["copies"]
        return counts


def parse_load_plan(answer: object, request: dict[str, Any]) -> LoadPlan:
    """ERP's answer, checked against the request it answers (known ids, sane numbers)."""

    if not isinstance(answer, dict):
        raise LoadPlanError("load_plan_not_an_object")
    try:
        bin_ids = {entry["id"] for entry in request["bins"]}
        item_ids = {entry["id"] for entry in request["items"]}
        requested = {entry["id"]: _count(entry["copies"]) for entry in request["items"]}
    except (KeyError, TypeError, LoadPlanError) as error:
        raise LoadPlanError("request_not_built_by_load_plan_request") from error
    try:
        bins = []
        for used in answer["bins"]:
            if used["bin_id"] not in bin_ids:
                raise LoadPlanError("load_plan_unknown_bin")
            placed = []
            for item in used["items"]:
                if item["item_id"] not in item_ids:
                    raise LoadPlanError("load_plan_unknown_item")
                position = [float(item[axis]) for axis in ("x_mm", "y_mm", "z_mm")]
                if not all(math.isfinite(v) and v >= 0.0 for v in position):
                    raise LoadPlanError("load_plan_bad_position")
                x, y, z = position
                placed.append({**item, "x_mm": x, "y_mm": y, "z_mm": z})
            copies = _count(used.get("copies", 1))
            if copies < 1:
                raise LoadPlanError("load_plan_bad_copies")
            bins.append({**used, "copies": copies, "items": placed})
        plan = LoadPlan(
            solver=str(answer["solver"]),
            feasible=_flag(answer["feasible"]),
            optimal=_flag(answer["optimal"]),
            bins_used=_count(answer["bins_used"]),
            unplaced={str(k): _count(v) for k, v in dict(answer["unplaced"]).items()},
            bins=tuple(bins),
        )
    except (KeyError, TypeError, ValueError, OverflowError) as error:
        if isinstance(error, LoadPlanError):
            raise
        raise LoadPlanError("load_plan_malformed") from error
    if any(not 1 <= v <= requested.get(k, 0) for k, v in plan.unplaced.items()):
        raise LoadPlanError("load_plan_bad_counts")
    return plan


def _count(value: object) -> int:
    """A JSON whole number: never a float (2.7, Infinity) or a boolean."""
    if type(value) is not int or value < 0:
        raise LoadPlanError("load_plan_bad_counts")
    return value


def _flag(value: object) -> bool:
    if type(value) is not bool:  # bool("false") would read as True
        raise LoadPlanError("load_plan_bad_flag")
    return value


def _positive(*values: float) -> None:
    numbers = all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in values)
    if not numbers or not all(math.isfinite(v) and v > 0.0 for v in values):
        raise LoadPlanError("sizes_and_weights_must_be_positive")


def _copies(copies: int, limit: int) -> None:
    if type(copies) is not int or not 1 <= copies <= limit:
        raise LoadPlanError("copies_must_be_a_positive_integer_within_the_limit")


def _sizes(length: int, width: int, height: int) -> None:
    if not (
        1 <= length <= MAX_LENGTH_MM and all(1 <= v <= MAX_WIDTH_HEIGHT_MM for v in (width, height))
    ):
        raise LoadPlanError("size_outside_the_optimizer_range")


def _weight(value: float) -> float:
    if not 0.001 <= float(value) <= MAX_WEIGHT_KG:
        raise LoadPlanError("weight_outside_the_optimizer_range")
    return float(value)


def _id(value: str) -> str:
    # the optimizer cuts ids at 80 characters: a longer id could collide with another
    if not isinstance(value, str) or not value.strip() or len(value) > MAX_ID_CHARS:
        raise LoadPlanError("id_required_up_to_80_characters")
    return value


__all__ = [
    "LOAD_PLAN_PATH",
    "PROPOSAL_NOTICE",
    "LoadItem",
    "LoadPlan",
    "LoadPlanError",
    "LoadSpace",
    "case_load_item",
    "load_plan_request",
    "parse_load_plan",
]
