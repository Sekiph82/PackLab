from __future__ import annotations

from dataclasses import replace

import pytest
from tests.core.test_revolved_design_model import _build as build_revolve

from packlab_core.closure_thread_profile import (
    CLOSURE_THREAD_CONTRACT,
    BottleFinishThread,
    CapThread,
    ClosureFitStatus,
    ClosureThreadError,
    attach_closure_thread,
    check_closure_fit,
)
from packlab_core.design_model import FeatureKind
from packlab_core.reconstruction import ScaleState

# Fixture neck is 2.8 mm_unverified across; values are entered, not a standard table.
FINISH = BottleFinishThread(
    t_diameter=2.8,
    e_diameter=2.6,
    i_diameter=2.0,
    h_height=1.0,
    s_start=0.1,
    pitch=0.3,
    turns=2.0,
    flank_angle_degrees=60.0,
    seal_land_width=0.3,
    seal_diameter=2.3,
    owner_measured=frozenset({"t_diameter"}),
)
CAP = CapThread(major_diameter=2.9, minor_diameter=2.65, pitch=0.3)


def _attach(finish=FINISH, cap=CAP, revolved=None):
    revolved = revolved or build_revolve()[-1]
    return revolved, attach_closure_thread(
        revolved,
        finish,
        cap,
        actor_id="operator-1",
        reason="Enter closure thread and seal land.",
        created_at_utc="2026-12-04T10:00:00Z",
    )


def test_attaches_thread_and_seal_land_to_neck_as_new_metric_unverified_revision() -> None:
    revolved, result = _attach()
    model = result.model
    assert model.previous_revision_id == revolved.model.revision_id
    assert model.scale_state is ScaleState.METRIC_UNVERIFIED
    assert result.finish_feature.feature_kind is FeatureKind.FINISH
    assert result.finish_feature in model.features
    value = next(p for p in model.parameters if p.parameter_id == "closure_thread_profile")
    data = value.as_dict()["value"]
    assert data["contract"] == CLOSURE_THREAD_CONTRACT
    neck = next(f for f in model.features if f.feature_kind is FeatureKind.NECK)
    assert data["neck_feature_id"] == neck.feature_id
    finish = data["bottle_finish"]
    assert finish["t_diameter"]["provenance"] == "OWNER_MEASUREMENT"
    assert finish["pitch"]["provenance"] == "ENTERED"
    assert finish["seal_land_width"] == {
        "value": 0.3,
        "unit": "mm_unverified",
        "scale_state": ScaleState.METRIC_UNVERIFIED.value,
        "provenance": "ENTERED",
    }
    assert finish["thread_depth"] == pytest.approx(0.1)
    assert data["physical_accuracy_validation_status"] == "DEFERRED_OWNER_VALIDATION"
    assert data["mold_use_authorized"] is False and data["thread_standard_inferred"] is False
    assert result.fit_check.status is ClosureFitStatus.CLEARANCE
    assert result.neck_profile_max_diameter == pytest.approx(2.8, rel=0.05)
    assert "thread_diameter_differs_from_fitted_neck_profile" not in result.review_codes
    # Re-attaching replaces, not duplicates, the closure parameter and feature.
    _, again = _attach(FINISH, None, replace(revolved, model=model))
    assert [p.parameter_id for p in again.model.parameters].count("closure_thread_profile") == 1
    assert len(again.model.features) == len(model.features)
    assert again.fit_check.status is ClosureFitStatus.NOT_CHECKED
    assert "closure_fit_not_checked" in again.review_codes


def test_neck_mismatch_is_flagged_for_review_not_refused() -> None:
    big = replace(
        FINISH,
        t_diameter=28.0,
        e_diameter=26.0,
        i_diameter=20.0,
        seal_diameter=23.0,
        pitch=3.0,
        h_height=10.0,
        owner_measured=frozenset(),
    )
    _, result = _attach(big, None)
    assert "thread_diameter_differs_from_fitted_neck_profile" in result.review_codes


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"pitch": 0.0}, "pitch_must_be_positive"),
        ({"e_diameter": 2.9}, "thread_depth_must_be_positive"),
        ({"i_diameter": 2.6}, "thread_root_must_leave_neck_wall"),
        ({"flank_angle_degrees": 170.0}, "thread_profile_wider_than_pitch"),
        ({"turns": 4.0}, "thread_length_exceeds_finish_height"),
        ({"seal_land_width": 0.5}, "seal_land_width_out_of_range"),
        ({"seal_diameter": 3.0}, "seal_diameter_out_of_range"),
        ({"starts": 0}, "starts_invalid"),
        ({"h_height": float("nan")}, "h_height_invalid"),
        ({"owner_measured": frozenset({"color"})}, "owner_measured_names_invalid"),
    ],
)
def test_invalid_finish_parameters_reject(change: dict[str, object], code: str) -> None:
    with pytest.raises(ClosureThreadError, match=code):
        replace(FINISH, **change)


@pytest.mark.parametrize(
    ("cap", "status"),
    [
        (CAP, ClosureFitStatus.CLEARANCE),
        (replace(CAP, major_diameter=2.75), ClosureFitStatus.INTERFERENCE),
        (replace(CAP, minor_diameter=2.55), ClosureFitStatus.INTERFERENCE),
        (replace(CAP, major_diameter=3.0, minor_diameter=2.85), ClosureFitStatus.NO_ENGAGEMENT),
        (replace(CAP, pitch=0.35), ClosureFitStatus.PITCH_MISMATCH),
    ],
)
def test_cap_clearance_interference_check(cap: CapThread, status: ClosureFitStatus) -> None:
    check = check_closure_fit(FINISH, cap)
    assert check.status is status
    assert check.as_dict()["unit"] == "mm_unverified"


def test_non_revolved_parent_is_refused() -> None:
    model = build_revolve()[-1].model
    with pytest.raises(ClosureThreadError, match="revolved_design_model_required"):
        attach_closure_thread(
            model,  # type: ignore[arg-type]
            FINISH,
            actor_id="operator-1",
            reason="x",
            created_at_utc="2026-12-04T10:00:00Z",
        )
