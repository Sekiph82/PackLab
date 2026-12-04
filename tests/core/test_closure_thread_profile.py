from __future__ import annotations

import copy
import math
from dataclasses import replace

import pytest
from tests.core.test_design_control_point_edits import _edit_profile
from tests.core.test_revolved_design_model import _build as build_revolve

from packlab_core.closure_thread_profile import (
    CLOSURE_THREAD_CONTRACT,
    BottleFinishThread,
    CapThread,
    ClosureFitStatus,
    ClosureThreadError,
    attach_closure_thread,
    check_closure_fit,
    closure_thread_stale_codes,
)
from packlab_core.design_control_point_edits import ControlPointAction
from packlab_core.design_model import (
    DesignModelFeatureReference,
    DesignModelParameter,
    FeatureKind,
    stable_feature_id,
)
from packlab_core.design_operations import create_revolve_operation
from packlab_core.design_profile import ProfilePoint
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
        ({"seal_diameter": 2.6}, "seal_land_outside_finish"),
        ({"seal_diameter": 2.2}, "seal_land_outside_finish"),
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


def _patched(revolved, **changes):
    # Test-only: bypass builders to reach refusal paths the fixture cannot produce.
    model = copy.copy(revolved.model)
    for name, value in changes.items():
        object.__setattr__(model, name, value)
    return replace(revolved, model=model)


def _with_neck_boundary(revolved, drop=False, **fields):
    parameters = []
    for item in revolved.model.parameters:
        if item.parameter_id == "feature_zone_metadata":
            value = item.as_dict()["value"]
            if drop:
                value["boundaries"] = [
                    b for b in value["boundaries"] if b["feature_kind"] != "neck"
                ]
            for boundary in value["boundaries"]:
                if boundary["feature_kind"] == "neck":
                    boundary.update(fields)
            item = DesignModelParameter(item.parameter_id, value, item.value_type)
        parameters.append(item)
    return _patched(revolved, parameters=tuple(parameters))


@pytest.mark.parametrize(
    ("mutate", "code"),
    [
        (lambda r: _patched(r, coordinate_unit="reconstruction_units"), "metric_unverified"),
        (
            lambda r: _patched(
                r,
                features=(
                    *r.model.features,
                    DesignModelFeatureReference(
                        stable_feature_id("container", FeatureKind.NECK, "extra-neck"),
                        "container",
                        FeatureKind.NECK,
                        "extra-neck",
                    ),
                ),
            ),
            "revolved_model_neck_zone_required",
        ),
        (lambda r: _with_neck_boundary(r, drop=True), "revolved_model_neck_zone_required"),
        (
            lambda r: _patched(
                r,
                parameters=tuple(
                    p for p in r.model.parameters if p.parameter_id != "feature_zone_metadata"
                ),
            ),
            "revolved_model_neck_zone_required",
        ),
        (lambda r: _with_neck_boundary(r, end_axial=20.0), "neck_zone_outside_profile"),
        (lambda r: _with_neck_boundary(r, start_axial="x"), "neck_zone_malformed"),
        (
            lambda r: replace(r, feature_zone_revision_id="design-profile-zones:other"),
            "revolved_model_evidence_mismatch",
        ),
    ],
)
def test_unusable_parent_models_are_refused(mutate, code: str) -> None:
    revolved = build_revolve()[-1]
    with pytest.raises(ClosureThreadError, match=code):
        _attach(revolved=mutate(revolved))


def test_finish_height_beyond_neck_zone_is_flagged() -> None:
    assert "finish_height_exceeds_fitted_neck_zone" not in _attach()[1].review_codes
    _, result = _attach(replace(FINISH, h_height=4.5))  # fixture neck zone spans 4.0
    assert "finish_height_exceeds_fitted_neck_zone" in result.review_codes


def test_closed_bounds_accept_exact_boundaries() -> None:
    depth = (FINISH.t_diameter - FINISH.e_diameter) / 2
    sharp_v = 2 * depth * math.tan(math.radians(30.0))
    assert replace(FINISH, pitch=sharp_v).pitch == sharp_v  # base == pitch: sharp V is valid
    with pytest.raises(ClosureThreadError, match="thread_profile_wider_than_pitch"):
        replace(FINISH, pitch=sharp_v * (1 - 1e-6))
    # (T - I) / 2 evaluates to 0.3999999999999999; the entered 0.4 is the documented maximum.
    widest = replace(FINISH, seal_land_width=0.4, seal_diameter=2.4)
    assert widest.seal_land_width == 0.4
    assert check_closure_fit(FINISH, replace(CAP, pitch=0.306)).status is ClosureFitStatus.CLEARANCE
    mismatch = check_closure_fit(FINISH, replace(CAP, pitch=0.3061))
    assert mismatch.status is ClosureFitStatus.PITCH_MISMATCH


def test_fit_codes_report_every_problem_and_line_to_line_contact() -> None:
    both = check_closure_fit(FINISH, replace(CAP, pitch=0.35, major_diameter=2.75))
    assert both.status is ClosureFitStatus.PITCH_MISMATCH
    assert both.codes == ("closure_fit_pitch_mismatch", "closure_fit_interference")
    _, result = _attach(cap=replace(CAP, pitch=0.35, major_diameter=2.75))
    assert {"closure_fit_pitch_mismatch", "closure_fit_interference"} <= set(result.review_codes)
    touching = check_closure_fit(FINISH, replace(CAP, major_diameter=2.8))
    assert touching.status is ClosureFitStatus.CLEARANCE
    assert touching.codes == ("closure_fit_line_to_line_contact",)
    assert check_closure_fit(FINISH, CAP).codes == ()


def test_neck_edit_after_attach_is_detected_and_neck_max_is_sampled_across_zone() -> None:
    revolved, attached = _attach()
    data = next(
        p for p in attached.model.parameters if p.parameter_id == "closure_thread_profile"
    ).as_dict()["value"]
    assert data["profile_id"] == revolved.profile.profile_id
    assert data["feature_zone_revision_id"] == revolved.feature_zone_revision_id
    assert data["computed_on_revision_id"] == revolved.model.revision_id
    carried = replace(revolved, model=attached.model)
    assert closure_thread_stale_codes(carried) == ()
    profile_feature, axis_feature = (
        next(f.feature_id for f in revolved.model.features if f.semantic_key == key)
        for key in ("fitted-profile", "principal-axis-z")
    )
    operation = create_revolve_operation(
        attached.model,
        revolved.profile,
        profile_feature_id=profile_feature,
        axis_feature_id=axis_feature,
        axis_origin=(0.0, 0.0, 0.0),
        axis_direction=(0.0, 0.0, 1.0),
        angle_degrees=360.0,
    )
    # Bulge the middle of the neck zone (10.75..14.75); its ends stay at radius 1.4.
    edit = _edit_profile(
        attached.model,
        revolved.profile,
        operation,
        ControlPointAction.MOVE,
        13,
        ProfilePoint(12.75, 1.6),
    )
    edited = replace(
        revolved,
        model=edit.model,
        profile=edit.profile,
        operation=edit.operation,
        preview=edit.preview,
    )
    assert closure_thread_stale_codes(edited) == ("closure_thread_neck_geometry_changed",)
    _, again = _attach(revolved=edited)
    assert "closure_thread_neck_geometry_changed" in again.review_codes
    assert again.neck_profile_max_diameter == pytest.approx(3.2)
    assert closure_thread_stale_codes(replace(edited, model=again.model)) == ()
