"""Parametric closure thread profile and seal land on a revolved Design Model (PL-0524).

Values are entered or come from earlier owner measurements; no thread standard table is
embedded or inferred. Every dimension stays mm_unverified / METRIC_UNVERIFIED until a real
measurement exists, and nothing here claims physical accuracy, seal performance or mold use.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, fields
from enum import StrEnum
from typing import Any

from .design_model import (
    DesignModelError,
    DesignModelFeatureReference,
    DesignModelParameter,
    DesignModelRevision,
    FeatureKind,
    ParameterType,
    revise_design_model_revision,
    stable_feature_id,
)
from .design_profile import DesignProfileError
from .reconstruction import ScaleState
from .revolved_design_model import RevolvedDesignModel

CLOSURE_THREAD_CONTRACT = "packlab.closure-thread-profile.v1"
CLOSURE_THREAD_PARAMETER_ID = "closure_thread_profile"
# Thread crest vs fitted neck envelope: a larger relative gap is flagged for review, not refused.
NECK_DIAMETER_REVIEW_RATIO = 0.10
PITCH_MATCH_TOLERANCE = 0.02
# Closed bounds compare with this relative tolerance so exact boundary entries stay accepted.
RELATIVE_TOLERANCE = 1e-9
_CONTROL_POINT_CONTRACT = "packlab.design-profile-control-points.v1"


class ClosureThreadError(ValueError):
    """Raised when thread/seal parameters are inconsistent or the parent model is unusable."""


class ValueProvenance(StrEnum):
    ENTERED = "ENTERED"
    OWNER_MEASUREMENT = "OWNER_MEASUREMENT"


class ClosureFitStatus(StrEnum):
    CLEARANCE = "CLEARANCE"
    INTERFERENCE = "INTERFERENCE"
    NO_ENGAGEMENT = "NO_ENGAGEMENT"
    PITCH_MISMATCH = "PITCH_MISMATCH"
    NOT_CHECKED = "NOT_CHECKED"


@dataclass(frozen=True, slots=True)
class BottleFinishThread:
    """Bottle neck finish in GPI/SPI-style letter names (parameters only, no tables).

    T thread crest diameter, E thread root diameter, I bore, H finish height,
    S top of finish to thread start; all mm_unverified. The seal land is the radial band
    of width seal_land_width centred on seal_diameter, and must lie between I and T.
    """

    t_diameter: float
    e_diameter: float
    i_diameter: float
    h_height: float
    s_start: float
    pitch: float
    turns: float
    flank_angle_degrees: float
    seal_land_width: float
    seal_diameter: float
    starts: int = 1
    provenance: ValueProvenance = ValueProvenance.ENTERED
    owner_measured: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        names = _dimension_names(self)
        for name in names:
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ClosureThreadError(f"{name}_invalid")
            if not math.isfinite(value) or value < 0:
                raise ClosureThreadError(f"{name}_invalid")
        if isinstance(self.starts, bool) or not isinstance(self.starts, int) or self.starts < 1:
            raise ClosureThreadError("starts_invalid")
        if not isinstance(self.provenance, ValueProvenance):
            raise ClosureThreadError("provenance_invalid")
        if not isinstance(self.owner_measured, frozenset) or not self.owner_measured <= set(names):
            raise ClosureThreadError("owner_measured_names_invalid")
        if self.pitch <= 0:
            raise ClosureThreadError("pitch_must_be_positive")
        if self.turns <= 0:
            raise ClosureThreadError("turns_must_be_positive")
        if not 0 < self.flank_angle_degrees < 180:
            raise ClosureThreadError("flank_angle_out_of_range")
        if not self.i_diameter > 0:
            raise ClosureThreadError("i_diameter_invalid")
        if not self.e_diameter < self.t_diameter:
            raise ClosureThreadError("thread_depth_must_be_positive")
        if not self.i_diameter < self.e_diameter:
            raise ClosureThreadError("thread_root_must_leave_neck_wall")
        # The tooth base (two flanks reaching full depth) must fit inside one pitch.
        depth = (self.t_diameter - self.e_diameter) / 2
        # A sharp V thread (base exactly one pitch) is valid.
        tooth_base = 2 * depth * math.tan(math.radians(self.flank_angle_degrees / 2))
        if _exceeds(tooth_base, self.pitch):
            raise ClosureThreadError("thread_profile_wider_than_pitch")
        if _exceeds(self.s_start + self.turns * self.pitch * self.starts, self.h_height):
            raise ClosureThreadError("thread_length_exceeds_finish_height")
        if not self.seal_land_width > 0 or _exceeds(
            self.seal_land_width, (self.t_diameter - self.i_diameter) / 2
        ):
            raise ClosureThreadError("seal_land_width_out_of_range")
        if _exceeds(self.i_diameter, self.seal_diameter) or _exceeds(
            self.seal_diameter, self.t_diameter
        ):
            raise ClosureThreadError("seal_diameter_out_of_range")
        if _exceeds(self.i_diameter + self.seal_land_width, self.seal_diameter) or _exceeds(
            self.seal_diameter, self.t_diameter - self.seal_land_width
        ):
            raise ClosureThreadError("seal_land_outside_finish")

    @property
    def thread_depth(self) -> float:
        return (self.t_diameter - self.e_diameter) / 2

    @property
    def neck_wall_under_root(self) -> float:
        return (self.e_diameter - self.i_diameter) / 2


@dataclass(frozen=True, slots=True)
class CapThread:
    """Internal cap thread: major (cap root, outermost) and minor (cap crest) diameters."""

    major_diameter: float
    minor_diameter: float
    pitch: float
    provenance: ValueProvenance = ValueProvenance.ENTERED
    owner_measured: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        names = _dimension_names(self)
        for name in names:
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ClosureThreadError(f"cap_{name}_invalid")
            if not math.isfinite(value) or value <= 0:
                raise ClosureThreadError(f"cap_{name}_invalid")
        if not self.minor_diameter < self.major_diameter:
            raise ClosureThreadError("cap_thread_depth_must_be_positive")
        if not isinstance(self.provenance, ValueProvenance):
            raise ClosureThreadError("provenance_invalid")
        if not isinstance(self.owner_measured, frozenset) or not self.owner_measured <= set(names):
            raise ClosureThreadError("owner_measured_names_invalid")


@dataclass(frozen=True, slots=True)
class ClosureFitCheck:
    status: ClosureFitStatus
    crest_radial_clearance: float | None
    root_radial_clearance: float | None
    radial_engagement: float | None
    codes: tuple[str, ...]

    def as_dict(self) -> dict[str, object]:
        return {
            "status": self.status.value,
            "codes": list(self.codes),
            "crest_radial_clearance": self.crest_radial_clearance,
            "root_radial_clearance": self.root_radial_clearance,
            "radial_engagement": self.radial_engagement,
            "unit": "mm_unverified",
            "basis": "nominal diameters only; no tolerance stack, no physical fit test",
        }


@dataclass(frozen=True, slots=True)
class ClosureThreadAttachment:
    model: DesignModelRevision
    finish_feature: DesignModelFeatureReference
    fit_check: ClosureFitCheck
    neck_profile_max_diameter: float
    review_codes: tuple[str, ...]


def check_closure_fit(finish: BottleFinishThread, cap: CapThread | None) -> ClosureFitCheck:
    """Nominal radial clearance/interference between bottle finish and cap thread."""
    if cap is None:
        return ClosureFitCheck(
            ClosureFitStatus.NOT_CHECKED, None, None, None, ("closure_fit_not_checked",)
        )
    crest = (cap.major_diameter - finish.t_diameter) / 2
    root = (cap.minor_diameter - finish.e_diameter) / 2
    engagement = (finish.t_diameter - cap.minor_diameter) / 2
    zero = RELATIVE_TOLERANCE * finish.t_diameter
    codes: list[str] = []
    if _exceeds(abs(cap.pitch - finish.pitch), PITCH_MATCH_TOLERANCE * finish.pitch):
        codes.append("closure_fit_pitch_mismatch")
    if crest < -zero or root < -zero:
        codes.append("closure_fit_interference")
    elif abs(crest) <= zero or abs(root) <= zero:
        codes.append("closure_fit_line_to_line_contact")
    if engagement <= zero:
        codes.append("closure_fit_no_engagement")
    status = next(
        (
            item
            for item in (
                ClosureFitStatus.PITCH_MISMATCH,
                ClosureFitStatus.INTERFERENCE,
                ClosureFitStatus.NO_ENGAGEMENT,
            )
            if f"closure_fit_{item.value.lower()}" in codes
        ),
        ClosureFitStatus.CLEARANCE,
    )
    return ClosureFitCheck(status, crest, root, engagement, tuple(codes))


def closure_thread_stale_codes(revolved: RevolvedDesignModel) -> tuple[str, ...]:
    """Flag a carried-forward closure parameter whose neck geometry has since changed."""
    if not isinstance(revolved, RevolvedDesignModel):
        raise ClosureThreadError("revolved_design_model_required")
    recorded = _parameter_value(revolved.model, CLOSURE_THREAD_PARAMETER_ID)
    if recorded is None:
        return ()
    if (
        recorded.get("profile_id") != revolved.profile.profile_id
        or recorded.get("feature_zone_revision_id") != revolved.feature_zone_revision_id
    ):
        return ("closure_thread_neck_geometry_changed",)
    return ()


def attach_closure_thread(
    revolved: RevolvedDesignModel,
    finish: BottleFinishThread,
    cap: CapThread | None = None,
    *,
    actor_id: str,
    reason: str,
    created_at_utc: str,
) -> ClosureThreadAttachment:
    """Return a new Design Model revision carrying the thread/seal land on its neck zone."""
    if not isinstance(revolved, RevolvedDesignModel):
        raise ClosureThreadError("revolved_design_model_required")
    if not isinstance(finish, BottleFinishThread) or not (
        cap is None or isinstance(cap, CapThread)
    ):
        raise ClosureThreadError("closure_thread_parameters_required")
    model = revolved.model
    if model.coordinate_unit != "mm_unverified":
        raise ClosureThreadError("closure_thread_requires_metric_unverified_model")
    necks = [item for item in model.features if item.feature_kind is FeatureKind.NECK]
    if len(necks) != 1:
        raise ClosureThreadError("revolved_model_neck_zone_required")
    neck = necks[0]
    zones = _parameter_value(model, "feature_zone_metadata")
    boundary = next(
        (
            item
            for item in (zones.get("boundaries", []) if isinstance(zones, dict) else [])
            if isinstance(item, dict) and item.get("feature_id") == neck.feature_id
        ),
        None,
    )
    if boundary is None:
        raise ClosureThreadError("revolved_model_neck_zone_required")
    try:
        start, end = float(boundary["start_axial"]), float(boundary["end_axial"])
    except (KeyError, TypeError, ValueError) as error:
        raise ClosureThreadError("revolved_model_neck_zone_malformed") from error
    # Same parent-id discipline as PL-0262: the model must carry the profile/zones we sample.
    control_points = next(
        (
            value
            for item in model.parameters
            if isinstance(value := item.as_dict()["value"], dict)
            and value.get("contract") == _CONTROL_POINT_CONTRACT
        ),
        None,
    )
    profile_source = control_points or _parameter_value(model, "fitted_profile_evidence") or {}
    if (
        profile_source.get("profile_id") != revolved.profile.profile_id
        or not isinstance(zones, dict)
        or zones.get("revision_id") != revolved.feature_zone_revision_id
    ):
        raise ClosureThreadError("revolved_model_evidence_mismatch")
    try:
        neck_diameter = 2 * max(
            revolved.profile.evaluate(start + (end - start) * index / 16).radius
            for index in range(17)
        )
    except DesignProfileError as error:
        raise ClosureThreadError("neck_zone_outside_profile") from error

    fit = check_closure_fit(finish, cap)
    review_codes = ["metric_unverified_until_measured", *closure_thread_stale_codes(revolved)]
    if abs(finish.t_diameter - neck_diameter) > NECK_DIAMETER_REVIEW_RATIO * neck_diameter:
        review_codes.append("thread_diameter_differs_from_fitted_neck_profile")
    if finish.h_height > end - start:
        review_codes.append("finish_height_exceeds_fitted_neck_zone")
    review_codes.extend(fit.codes)

    finish_feature = DesignModelFeatureReference(
        stable_feature_id(neck.component_id, FeatureKind.FINISH, "closure-thread"),
        neck.component_id,
        FeatureKind.FINISH,
        "closure-thread",
    )
    parameter = DesignModelParameter(
        CLOSURE_THREAD_PARAMETER_ID,
        {
            "contract": CLOSURE_THREAD_CONTRACT,
            "neck_feature_id": neck.feature_id,
            "profile_id": revolved.profile.profile_id,
            "feature_zone_revision_id": revolved.feature_zone_revision_id,
            "computed_on_revision_id": model.revision_id,
            "neck_zone_axial": [start, end],
            "finish_feature_id": finish_feature.feature_id,
            "bottle_finish": {
                **_values(finish),
                "starts": finish.starts,
                "thread_depth": finish.thread_depth,
                "neck_wall_under_root": finish.neck_wall_under_root,
            },
            "cap_thread": None if cap is None else _values(cap),
            "fit_check": fit.as_dict(),
            "neck_profile_max_diameter": neck_diameter,
            "review_codes": review_codes,
            "scale_state": ScaleState.METRIC_UNVERIFIED.value,
            "thread_standard_inferred": False,
            "seal_performance_inferred": False,
            "physical_accuracy_validation_status": "DEFERRED_OWNER_VALIDATION",
            "mold_use_authorized": False,
        },
        ParameterType.OBJECT,
    )
    try:
        updated = revise_design_model_revision(
            model,
            parameters=(
                *(p for p in model.parameters if p.parameter_id != CLOSURE_THREAD_PARAMETER_ID),
                parameter,
            ),
            features=(
                *(f for f in model.features if f.feature_id != finish_feature.feature_id),
                finish_feature,
            ),
            actor_id=actor_id,
            reason=reason,
            created_at_utc=created_at_utc,
        )
    except DesignModelError as error:
        raise ClosureThreadError("closure_thread_model_revision_invalid") from error
    return ClosureThreadAttachment(updated, finish_feature, fit, neck_diameter, tuple(review_codes))


def _exceeds(value: float, bound: float) -> bool:
    return value > bound + RELATIVE_TOLERANCE * max(abs(value), abs(bound))


def _parameter_value(model: DesignModelRevision, parameter_id: str) -> dict[str, Any] | None:
    value = next(
        (item.as_dict()["value"] for item in model.parameters if item.parameter_id == parameter_id),
        None,
    )
    return value if isinstance(value, dict) else None


def _dimension_names(value: BottleFinishThread | CapThread) -> tuple[str, ...]:
    skip = {"starts", "provenance", "owner_measured"}
    return tuple(item.name for item in fields(value) if item.name not in skip)


def _values(value: BottleFinishThread | CapThread) -> dict[str, object]:
    # Per-value provenance: owner_measured names override the record-level provenance.
    return {
        name: {
            "value": float(getattr(value, name)),
            "unit": "degrees" if name == "flank_angle_degrees" else "mm_unverified",
            "scale_state": "UNVERIFIED"
            if name == "flank_angle_degrees"
            else ScaleState.METRIC_UNVERIFIED.value,
            "provenance": (
                ValueProvenance.OWNER_MEASUREMENT.value
                if name in value.owner_measured
                else value.provenance.value
            ),
        }
        for name in _dimension_names(value)
    }


__all__ = [
    "CLOSURE_THREAD_CONTRACT",
    "BottleFinishThread",
    "CapThread",
    "ClosureFitCheck",
    "ClosureFitStatus",
    "ClosureThreadAttachment",
    "ClosureThreadError",
    "ValueProvenance",
    "attach_closure_thread",
    "check_closure_fit",
    "closure_thread_stale_codes",
]
