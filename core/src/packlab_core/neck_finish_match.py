"""Neck finish recognition from the fitted Design Model and the owner's finish catalogue (PL-0488 b).

No thread standard table is embedded (PL-0524): the catalogue holds the finishes the owner
enters from supplier datasheets (for example a 28 mm PCO 1881 or a GPI 400 finish they buy).
The fitted profile gives the neck envelope: the top run of the revolved profile above the
support ring or shoulder, its median diameter (about the thread crest T) and its height (about
the finish height H, down to the support ring or shoulder). Each catalogue finish is compared
on T and H within a tolerance from the scan's scale uncertainty; the result names the closest
finishes, never a measured or certified finish. Relative (unscaled) profiles are refused.
"""

from __future__ import annotations

import hashlib
import json
import math
import statistics
from collections.abc import Sequence
from dataclasses import dataclass

from .reconstruction import ScaleState

METHOD = "fitted_neck_envelope_vs_owner_catalogue_v2"
NECK_RATIO = 0.75  # the neck (and the top of the profile) must be under this x body radius
STEP_MM = 1.0  # a radius this much over the neck's median ends the neck (ring or shoulder)
STEP_RATIO = 0.05  # ... or this fraction of the neck radius, whichever is larger
EDGE_RATIO = 0.25  # the neck ends where the radius first rises this fraction of that step
MIN_TOLERANCE_T_MM = 0.8  # crest diameter: scan noise and the thread itself
MIN_TOLERANCE_H_MM = 1.5  # finish height: where the support ring/shoulder starts is soft
CLEAR_MARGIN = 0.5  # the runner-up must score this much worse for a single match
NOISE_SIGMAS = 4.0  # the step and the neck edge stay this many noise sigmas (MAD) clear
SEED_MM = 3.0  # the neck run starts from the samples this close to the top (a rounded lip)


class NeckFinishMatchError(ValueError):
    """Typed refusal; ``code`` is stable, the message owner-readable."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code


def _positive_mm(value: object) -> bool:
    return (
        not isinstance(value, bool)
        and isinstance(value, (int, float))
        and math.isfinite(value)
        and 0 < value < 500
    )


@dataclass(frozen=True, slots=True)
class NeckEnvelope:
    t_diameter_mm: float  # median neck diameter above the ring/shoulder (thread crest region)
    h_height_mm: float  # top of the profile down to the support ring or shoulder
    body_diameter_mm: float

    def __post_init__(self) -> None:
        if not all(
            _positive_mm(v) for v in (self.t_diameter_mm, self.h_height_mm, self.body_diameter_mm)
        ):
            raise NeckFinishMatchError("profile_invalid", "the neck envelope is not usable")


@dataclass(frozen=True, slots=True)
class CatalogueFinish:
    name: str
    t_diameter_mm: float
    h_height_mm: float
    source: str = ""  # e.g. supplier datasheet the owner copied it from

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name.strip():
            raise NeckFinishMatchError("catalogue_entry_invalid", "every finish needs a name")
        if not (_positive_mm(self.t_diameter_mm) and _positive_mm(self.h_height_mm)):
            raise NeckFinishMatchError(
                "catalogue_entry_invalid",
                f"{self.name}: T and H must be numbers between 0 and 500 mm",
            )


def _point(item: object) -> tuple[float, float]:
    if isinstance(item, (tuple, list)) and len(item) == 2:
        a, r = item
        if (
            all(
                not isinstance(v, bool) and isinstance(v, (int, float)) and math.isfinite(v)
                for v in (a, r)
            )
            and r >= 0
        ):
            return float(a), float(r)
    raise NeckFinishMatchError("profile_invalid", "the Design Model profile is unusable")


def neck_envelope(
    points: Sequence[tuple[float, float]], *, scale_state: ScaleState
) -> NeckEnvelope:
    """``points``: (axial, radius) of the revolved body profile in mm, any order.

    Walks down from the top: the neck ends at the first radius more than a step over the
    median of the neck so far (the support ring, a transfer bead or the shoulder). T is the
    median neck diameter above that point, H the height from the top down to it. The
    profile must be the bottle without its closure: a closure narrower than 0.75 x body
    cannot be told apart from a neck and would be measured as one."""
    # A fitted Design Model is never metric-verified; anything but metric-unverified is refused.
    if scale_state is not ScaleState.METRIC_UNVERIFIED:
        raise NeckFinishMatchError(
            "scale_not_metric",
            f"the Design Model scale is {scale_state!s}, not metric-unverified mm: set the "
            "scale from the mat first",
        )
    ordered = sorted(_point(item) for item in points)
    if len(ordered) < 2:
        raise NeckFinishMatchError("profile_invalid", "the Design Model profile is unusable")
    body = max(r for _a, r in ordered)
    top_axial, top_radius = ordered[-1]
    if body <= 0 or top_radius > NECK_RATIO * body:
        raise NeckFinishMatchError(
            "no_narrow_neck",
            "the top of the Design Model is not clearly narrower than the body "
            f"(top Ø {2 * top_radius:.1f} mm vs body Ø {2 * body:.1f} mm): a wide-mouth "
            "jar or a wide closure still on; no neck finish to match",
        )
    seed = min(sum(a >= top_axial - SEED_MM for a, _r in ordered), len(ordered) - 1)
    neck = [r for _a, r in ordered[len(ordered) - seed :]]
    for index in range(len(ordered) - seed - 1, -1, -1):
        axial, radius = ordered[index]
        reference = statistics.median(neck)
        noise = 1.4826 * statistics.median(abs(r - reference) for r in neck)
        limit = reference + max(STEP_MM, STEP_RATIO * reference, NOISE_SIGMAS * noise)
        if radius > limit:
            # the median, not the max: the fitted profile is smooth (no thread detail) and the
            # last samples before the step can already sit on a shoulder cone
            crest = statistics.median(neck)
            if crest > NECK_RATIO * body:
                break
            # the neck ends where the profile first leaves the neck radius (a cone starts
            # widening well before it is a full step wider)
            edge = crest + max(EDGE_RATIO * (limit - reference), NOISE_SIGMAS * noise)
            # search up from the step (never down from the top: a top bead or noisy top
            # samples above the edge would cut the finish short)
            below = index
            while below + 1 < len(ordered) and ordered[below + 1][1] > edge:
                below += 1
            if below + 1 == len(ordered):
                raise NeckFinishMatchError(
                    "no_narrow_neck", "the neck never settles under the ring or shoulder"
                )
            (a0, r0), (a1, r1) = ordered[below], ordered[below + 1]
            start = a1 - (edge - r1) * (a1 - a0) / (r0 - r1)  # r0 > edge >= r1
            return NeckEnvelope(2 * crest, top_axial - start, 2 * body)
        neck.append(radius)
    raise NeckFinishMatchError(
        "no_narrow_neck", "no support ring or shoulder found under a narrow neck"
    )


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
        try:
            canonical = json.dumps(record, sort_keys=True, allow_nan=False)
        except (TypeError, ValueError) as error:
            raise NeckFinishMatchError("record_invalid", f"record context: {error}") from error
        record["record_sha256"] = hashlib.sha256(canonical.encode()).hexdigest()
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
        raise NeckFinishMatchError(
            "uncertainty_invalid", "scale uncertainty must be at least 0 and under 0.5"
        )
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
