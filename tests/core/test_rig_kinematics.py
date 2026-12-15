"""PL-0526: jib + head kinematics and safe motion envelope on SYNTHETIC rig geometry.

The geometry below is invented to exercise the maths (pivot 1.4 m high, 1.2 m arm, camera
100 mm above the arm tip, 54 deg vertical field of view). It is not the owner's rig and proves
nothing physical; real values come from PL-0533.
"""

from __future__ import annotations

import dataclasses
import json
import math

import pytest

from packlab_core.rig_kinematics import (
    JointTarget,
    ProductEnvelope,
    RigKinematicsError,
    StationGeometry,
    forward,
    plan_station_run,
    solve_shot,
)
from packlab_core.station_recipe import StationRecipe, owner_recipe

SYNTHETIC = StationGeometry(
    base_distance_mm=1200.0,
    pivot_height_mm=1400.0,
    arm_length_mm=1200.0,
    head_offset_z_mm=100.0,
    jib_tilt_min_deg=-85.0,
    jib_tilt_max_deg=120.0,
    head_tilt_min_deg=-90.0,
    head_tilt_max_deg=30.0,
    platter_radius_mm=225.0,
    camera_fov_deg=54.0,
    park_jib_tilt_deg=0.0,
    source="SYNTHETIC",
)
BOTTLE_3L = ProductEnvelope(radius_mm=80.0, height_mm=400.0)


def test_owner_recipe_solves_all_81_shots_on_synthetic_rig() -> None:
    plan = plan_station_run(owner_recipe(), SYNTHETIC, BOTTLE_3L)
    assert len(plan.poses) == 81
    assert all(p.clearance_mm >= SYNTHETIC.clearance_mm for p in plan.poses)
    top = plan.poses[-1]
    assert top.shot.top_down and top.joints.head_tilt_deg == -90.0
    assert abs(top.camera_mm[0]) < 1e-6 and top.camera_mm[2] > BOTTLE_3L.height_mm
    # A fixed-length jib cannot keep one distance; each ring gets its own.
    distances = sorted({round(p.distance_mm) for p in plan.poses})
    assert len(distances) == 6


def test_forward_kinematics_round_trips_and_looks_at_the_target() -> None:
    plan = plan_station_run(owner_recipe(), SYNTHETIC, BOTTLE_3L)
    target = (0.0, 0.0, BOTTLE_3L.target_height_mm)
    for pose in plan.poses:
        camera, direction = forward(SYNTHETIC, pose.joints)
        assert camera == pytest.approx(pose.camera_mm, abs=1e-4)
        to_target = [t - c for t, c in zip(target, camera, strict=True)]
        length = math.sqrt(sum(v * v for v in to_target))
        assert length == pytest.approx(pose.distance_mm, abs=1e-4)
        unit = [v / length for v in to_target]
        assert sum(a * b for a, b in zip(unit, direction, strict=True)) == pytest.approx(1.0)
        elevation = math.degrees(math.asin(-direction[2]))
        assert elevation == pytest.approx(pose.shot.elevation_deg, abs=1e-6)


def test_one_unit_moves_at_a_time_and_platter_only_while_arm_is_still() -> None:
    plan = plan_station_run(owner_recipe(), SYNTHETIC, BOTTLE_3L)
    assert {step.unit for step in plan.steps} == {"jib", "head", "platter"}
    captures = [step.then_capture for step in plan.steps if step.then_capture]
    assert captures == [shot.shot_id for shot in owner_recipe().shots()]
    assert all(step.unit == "platter" for step in plan.steps if step.then_capture)
    # The jib moves once per ring and the top-down shot, plus the final park.
    assert sum(step.unit == "jib" for step in plan.steps) == 7
    assert plan.steps[-1].unit == "jib"
    assert plan.steps[-1].target["jib_tilt_deg"] == SYNTHETIC.park_jib_tilt_deg
    # Within a ring nothing but the platter moves between captures.
    for before, after in zip(plan.steps, plan.steps[1:], strict=False):
        if before.then_capture and after.unit != "platter":
            assert after.unit == "jib"


def test_plan_dict_is_unverified_planning_only() -> None:
    body = plan_station_run(owner_recipe(), SYNTHETIC, BOTTLE_3L).as_dict()
    json.dumps(body)
    assert body["units"] == "mm_unverified"
    assert body["geometry_source"] == "SYNTHETIC"
    assert body["hardware_control_performed"] is False
    assert body["physical_validation"] == "DEFERRED_PL_0533"
    assert body["authority_class"] == "PLANNED_RIG_MOTION"
    assert body["scan_master_replaced"] is False
    assert len(body["poses"]) == 81


@pytest.mark.parametrize(
    ("changes", "product", "code", "shot"),
    [
        ({"arm_length_mm": 300.0}, BOTTLE_3L, "elevation_unreachable", "e10-s01"),
        ({"jib_tilt_min_deg": -40.0}, BOTTLE_3L, "jib_tilt_outside_limits", "e10-s01"),
        ({"head_tilt_min_deg": -60.0}, BOTTLE_3L, "head_tilt_outside_limits", "top"),
        ({"camera_fov_deg": 20.0}, BOTTLE_3L, "product_does_not_fit_frame", "e10-s01"),
        ({}, ProductEnvelope(300.0, 1000.0), "product_does_not_fit_frame", "e10-s01"),
    ],
)
def test_unreachable_or_unsafe_shots_are_refused_at_plan_time(changes, product, code, shot):
    geometry = dataclasses.replace(SYNTHETIC, **changes)
    with pytest.raises(RigKinematicsError) as caught:
        plan_station_run(owner_recipe(), geometry, product)
    assert caught.value.code == code and caught.value.shot == shot


def test_late_stop_overshoot_is_checked_along_the_transit() -> None:
    careful = dataclasses.replace(SYNTHETIC, min_camera_height_mm=310.0, transit_speed_mm_s=1.0)
    plan_station_run(owner_recipe(), careful, BOTTLE_3L)  # the shots themselves are fine
    fast = dataclasses.replace(careful, transit_speed_mm_s=3000.0)
    with pytest.raises(RigKinematicsError) as caught:
        plan_station_run(owner_recipe(), fast, BOTTLE_3L)
    assert caught.value.code == "transit_camera_too_low"


def test_clearance_refusal_when_the_camera_would_touch_the_product() -> None:
    tight = dataclasses.replace(SYNTHETIC, clearance_mm=600.0)
    with pytest.raises(RigKinematicsError) as caught:
        solve_shot(tight, BOTTLE_3L, owner_recipe().shots()[16])
    assert caught.value.code == "clearance_too_small" and caught.value.shot == "e20-s01"


def test_recipe_without_top_down_does_not_need_overhead_reach() -> None:
    no_top = dataclasses.replace(SYNTHETIC, head_tilt_min_deg=-60.0)
    plan = plan_station_run(StationRecipe.create(top_down=False), no_top, BOTTLE_3L)
    assert len(plan.poses) == 80


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"arm_length_mm": 0.0}, "arm_length_mm_invalid"),
        ({"base_distance_mm": float("nan")}, "base_distance_mm_invalid"),
        ({"jib_tilt_min_deg": 130.0}, "jib_tilt_limits_invalid"),
        ({"head_tilt_max_deg": 95.0}, "head_tilt_limits_invalid"),
        ({"park_jib_tilt_deg": 150.0}, "park_jib_tilt_outside_limits"),
        ({"frame_fill": 1.5}, "frame_fill_invalid"),
        ({"camera_fov_deg": 175.0}, "camera_fov_deg_invalid"),
        ({"source": "MEASURED_BY_GUESS"}, "geometry_source_invalid"),
        ({"stop_latency_s": True}, "stop_latency_s_invalid"),
    ],
)
def test_bad_geometry_is_refused(changes, code) -> None:
    with pytest.raises(RigKinematicsError, match=code):
        dataclasses.replace(SYNTHETIC, **changes)


def test_bad_product_and_default_source_is_unmeasured() -> None:
    with pytest.raises(RigKinematicsError, match="product_height_invalid"):
        ProductEnvelope(80.0, 0.0)
    fields = {f.name: getattr(SYNTHETIC, f.name) for f in dataclasses.fields(SYNTHETIC)}
    fields.pop("source")
    assert StationGeometry(**fields).source == "UNMEASURED"
    camera, direction = forward(SYNTHETIC, JointTarget(0.0, 0.0, -90.0, 0.0))
    assert camera == pytest.approx((0.0, 0.0, 1500.0))
    assert direction == pytest.approx((0.0, 0.0, -1.0), abs=1e-12)


def test_arm_tip_and_head_riser_are_kept_above_the_table() -> None:
    # Review V01 F1: camera high on a riser, arm tip below the platter top beside the platter.
    low_arm = dataclasses.replace(
        SYNTHETIC,
        base_distance_mm=600.0,
        pivot_height_mm=300.0,
        arm_length_mm=400.0,
        head_offset_z_mm=400.0,
        frame_fill=1.0,
        jib_tilt_min_deg=-90.0,
    )
    one_ring = StationRecipe.create((10.0,), 16, top_down=False)
    with pytest.raises(RigKinematicsError) as caught:
        plan_station_run(one_ring, low_arm, BOTTLE_3L)
    assert caught.value.code == "clearance_too_small" and caught.value.shot == "e10-s01"
    deep_table = dataclasses.replace(low_arm, table_z_mm=-1000.0)
    plan = plan_station_run(one_ring, deep_table, BOTTLE_3L)
    assert plan.poses[0].joints.jib_tilt_deg < -80.0  # the same pose is fine over a deep table


def test_camera_below_minimum_height_is_refused() -> None:
    high_floor = dataclasses.replace(SYNTHETIC, min_camera_height_mm=400.0)
    with pytest.raises(RigKinematicsError) as caught:
        plan_station_run(owner_recipe(), high_floor, BOTTLE_3L)
    assert caught.value.code == "camera_too_low" and caught.value.shot == "e10-s01"


def test_table_above_platter_top_and_non_text_source_are_refused() -> None:
    with pytest.raises(RigKinematicsError, match="table_z_mm_invalid"):
        dataclasses.replace(SYNTHETIC, table_z_mm=10.0)
    with pytest.raises(RigKinematicsError, match="geometry_source_invalid"):
        dataclasses.replace(SYNTHETIC, source=["SYNTHETIC"])  # type: ignore[arg-type]
