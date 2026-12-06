"""Neck finish recognition from the fitted Design Model and the owner's finish catalogue (PL-0488 b).

No thread standard table is embedded (PL-0524): the catalogue holds the finishes the owner
enters from supplier datasheets (for example a 28 mm PCO 1881 or a GPI 400 finish they buy).
The fitted profile gives the neck envelope: the top run of the revolved profile that is clearly
narrower than the body, its largest diameter (about the thread crest T) and its height (about
the finish height H, down to the support ring or shoulder). Each catalogue finish is compared
on T and H within a tolerance from the scan's scale uncertainty; the result names the closest
finishes, never a measured or certified finish. Everything stays METRIC_UNVERIFIED.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Sequence
from dataclasses import dataclass

METHOD = "fitted_neck_envelope_vs_owner_catalogue_v1"
NECK_RATIO = 0.75  # a neck is at most this fraction of the body radius
MIN_TOLERANCE_T_MM = 0.8  # crest diameter: scan noise and the thread itself
MIN_TOLERANCE_H_MM = 1.5  # finish height: where the support ring/shoulder starts is soft
CLEAR_MARGIN = 0.5  # the runner-up must score this much worse for a single match


class NeckFinishMatchError(ValueError):
    """Typed refusal; ``code`` is stable, the message owner-readable."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code


@dataclass(frozen=True, slots=True)
class NeckEnvelope:
    t_diameter_mm: float  # largest neck diameter (thread crest region)
    h_height_mm: float  # top of the profile down to where the neck widens
    body_diameter_mm: float


@dataclass(frozen=True, slots=True)
class CatalogueFinish:
    name: str
    t_diameter_mm: float
    h_height_mm: float
    source: str = ""  # e.g. supplier datasheet the owner copied it from

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name.strip():
            raise NeckFinishMatchError("catalogue_entry_invalid", "every finish needs a name")
        for value in (self.t_diameter_mm, self.h_height_mm):
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
                or not 0 < value < 500
            ):
                raise NeckFinishMatchError(
                    "catalogue_entry_invalid",
                    f"{self.name}: T and H must be numbers between 0 and 500 mm",
                )


def neck_envelope(points: Sequence[tuple[float, float]]) -> NeckEnvelope:
    """``points``: (axial, radius) of the revolved profile in mm, any order."""
    ordered = sorted((float(a), float(r)) for a, r in points)
    if len(ordered) < 2 or any(not (math.isfinite(a) and math.isfinite(r)) for a, r in ordered):
        raise NeckFinishMatchError("profile_invalid", "the Design Model profile is unusable")
    body = max(r for _a, r in ordered)
    limit = NECK_RATIO * body
    if body <= 0 or ordered[-1][1] > limit:
        raise NeckFinishMatchError(
            "no_narrow_neck",
            "the top of the Design Model is not clearly narrower than the body "
            f"(top Ø {2 * ordered[-1][1]:.1f} mm vs body Ø {2 * body:.1f} mm): a wide-mouth "
            "jar or a cap still on; no neck finish to match",
        )
    index = len(ordered) - 1
    while index > 0 and ordered[index - 1][1] <= limit:
        index -= 1
    top = ordered[-1][0]
    if index == 0:
        raise NeckFinishMatchError("no_body", "the whole profile is narrow; no body to compare")
    (a0, r0), (a1, r1) = ordered[index - 1], ordered[index]
    start = a1 if r0 == r1 else a0 + (limit - r0) * (a1 - a0) / (r1 - r0)
    crest = max(r for _a, r in ordered[index:])
    return NeckEnvelope(2 * crest, top - start, 2 * body)


@dataclass(frozen=True, slots=True)
class FinishMatch:
    status: str  # matched / ambiguous / no_match
    envelope: NeckEnvelope
    tolerance_t_mm: float
    tolerance_h_mm: float
    ranked: tuple[tuple[CatalogueFinish, float, float, float], ...]  # finish, dT, dH, score

    def as_dict(self, **context: object) -> dict[str, object]:
        record: dict[str, object] = {
            **context,
            "method": METHOD,
            "provenance": "DERIVED_FROM_FITTED_DESIGN_MODEL",
            "scale_state": "METRIC_UNVERIFIED",
            "catalogue_source": "OWNER_ENTERED",
            "standard_table_embedded": False,
            "status": self.status,
            "neck_t_diameter_mm": round(self.envelope.t_diameter_mm, 3),
            "neck_h_height_mm": round(self.envelope.h_height_mm, 3),
            "body_diameter_mm": round(self.envelope.body_diameter_mm, 3),
            "tolerance_t_mm": round(self.tolerance_t_mm, 3),
            "tolerance_h_mm": round(self.tolerance_h_mm, 3),
            "candidates": [
                {
                    "name": finish.name,
                    "source": finish.source,
                    "t_diameter_mm": finish.t_diameter_mm,
                    "h_height_mm": finish.h_height_mm,
                    "delta_t_mm": round(dt, 3),
                    "delta_h_mm": round(dh, 3),
                    "score": round(score, 4),
                }
                for finish, dt, dh, score in self.ranked
            ],
        }
        record["record_sha256"] = hashlib.sha256(
            json.dumps(record, sort_keys=True).encode()
        ).hexdigest()
        return record


def match_neck_finish(
    envelope: NeckEnvelope,
    catalogue: Sequence[CatalogueFinish],
    *,
    scale_uncertainty: float = 0.0,
) -> FinishMatch:
    """Rank the owner's finishes by the larger of |dT|/tolT and |dH|/tolH (<= 1 fits).

    ``scale_uncertainty``: relative 1-sigma of the Design Model's scale (0.01 = 1 %); the
    tolerances grow to twice the size it moves T and H."""
    if not catalogue:
        raise NeckFinishMatchError(
            "catalogue_empty",
            "no finishes in the catalogue: enter the finishes you use from their datasheets",
        )
    if not (math.isfinite(scale_uncertainty) and 0 <= scale_uncertainty < 0.5):
        raise NeckFinishMatchError("uncertainty_invalid", "scale uncertainty must be 0-0.5")
    tol_t = max(MIN_TOLERANCE_T_MM, 2 * scale_uncertainty * envelope.t_diameter_mm)
    tol_h = max(MIN_TOLERANCE_H_MM, 2 * scale_uncertainty * envelope.h_height_mm)
    ranked = sorted(
        (
            (
                finish,
                envelope.t_diameter_mm - finish.t_diameter_mm,
                envelope.h_height_mm - finish.h_height_mm,
                max(
                    abs(envelope.t_diameter_mm - finish.t_diameter_mm) / tol_t,
                    abs(envelope.h_height_mm - finish.h_height_mm) / tol_h,
                ),
            )
            for finish in catalogue
        ),
        key=lambda item: (item[3], item[0].name),
    )
    fitting = [item for item in ranked if item[3] <= 1.0]
    if not fitting:
        status = "no_match"
    elif len(ranked) == 1 or ranked[1][3] - ranked[0][3] >= CLEAR_MARGIN:
        status = "matched"
    else:
        status = "ambiguous"
    return FinishMatch(status, envelope, tol_t, tol_h, tuple(ranked))
