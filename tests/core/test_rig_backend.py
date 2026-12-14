"""PL-0527: StationRig on the simulated arm and the PL-0425 simulated turntable."""

from __future__ import annotations

import pytest
from test_rig_kinematics import BOTTLE_3L, SYNTHETIC

from packlab_core.config import ConfigError
from packlab_core.rig_backend import (
    RigError,
    RigState,
    SimulatedArm,
    SimulatedArmFaults,
    StationRig,
    capture_station_enabled,
)
from packlab_core.rig_kinematics import MotionStep, plan_station_run
from packlab_core.station_recipe import owner_recipe
from packlab_core.turntable_driver import SimulatedTurntableTransport, TurntableDriver

JIB_STEP = MotionStep("jib", {"jib_tilt_deg": -40.0, "jib_pan_deg": 0.0})


def _rig(faults: SimulatedArmFaults = SimulatedArmFaults(), **kwargs) -> StationRig:
    arm = SimulatedArm(seed=7, faults=faults)
    turntable = TurntableDriver(SimulatedTurntableTransport(seed=7))
    return StationRig(arm, turntable, **kwargs)


def _ready(rig: StationRig) -> StationRig:
    rig.connect()
    rig.home()
    return rig


def test_full_81_shot_plan_runs_on_the_simulated_rig() -> None:
    plan = plan_station_run(owner_recipe(), SYNTHETIC, BOTTLE_3L)
    rig = _ready(_rig())
    captured = []
    for step in plan.steps:
        result = rig.execute(step)
        for axis, wanted in result.target.items():
            reported = result.reported[axis]
            if axis == "platter_deg":
                assert abs((reported - wanted + 180.0) % 360.0 - 180.0) <= 0.5
            else:
                assert abs(reported - wanted) <= rig.tolerance_deg + 0.05
        if step.then_capture:
            captured.append(step.then_capture)
    assert len(captured) == 81
    assert rig.state is RigState.IDLE and rig.homed
    arm_commands = rig.arm.commands  # type: ignore[attr-defined]
    assert all(
        set(c) <= {"jib_tilt_deg", "jib_pan_deg", "tilt_deg", "pan_deg"} for c in arm_commands
    )


def test_motion_is_refused_before_connect_and_before_homing() -> None:
    rig = _rig()
    with pytest.raises(RigError, match="motion_refused"):
        rig.execute(JIB_STEP)
    rig.connect()
    with pytest.raises(RigError, match="not_homed"):
        rig.execute(JIB_STEP)
    with pytest.raises(RigError, match="already_connected"):
        rig.connect()


@pytest.mark.parametrize(
    ("faults", "code"),
    [
        (SimulatedArmFaults(layout_lost_on_move=1), "layout_lost"),
        (SimulatedArmFaults(stall_on_move=1), "position_error"),
        (SimulatedArmFaults(stuck_moving_on_move=1), "settle_timeout"),
        (SimulatedArmFaults(disconnect_on_move=1), "not_connected"),
    ],
)
def test_arm_faults_latch_and_need_acknowledge_reset_and_rehome(faults, code) -> None:
    rig = _ready(_rig(faults, move_timeout_s=10.0))
    with pytest.raises(RigError) as caught:
        rig.execute(JIB_STEP)
    assert caught.value.code == code
    assert rig.state is RigState.FAULT and not rig.homed and rig.fault_code == code
    with pytest.raises(RigError, match="motion_refused"):
        rig.execute(JIB_STEP)
    with pytest.raises(RigError, match="acknowledgement_required"):
        rig.reset("forged")
    rig.reset(rig.acknowledge("operator-1"))
    assert rig.state is RigState.IDLE and not rig.homed
    with pytest.raises(RigError, match="not_homed"):
        rig.execute(JIB_STEP)
    # Re-form the layout (reconnect) and home before moving again.
    rig.disconnect()
    rig.connect()
    rig.home()
    rig.execute(JIB_STEP)


def test_emergency_stop_request_is_honoured_during_an_arm_move() -> None:
    rig = _ready(_rig())
    rig.request_emergency_stop()
    with pytest.raises(RigError, match="emergency_stop"):
        rig.execute(JIB_STEP)
    assert rig.state is RigState.ESTOP_LATCHED and not rig.homed
    assert rig.turntable.state.value == "ESTOP_LATCHED"
    rig.disconnect()
    assert rig.state is RigState.ESTOP_LATCHED  # a disconnect does not clear the latch
    with pytest.raises(RigError, match="motion_refused"):
        rig.home()
    rig.reset(rig.acknowledge("operator-1"))
    assert rig.turntable.state.value == "IDLE"
    assert [entry["event"] for entry in rig.log][-1] == "reset"


def test_connect_refuses_a_rig_whose_layout_is_not_formed() -> None:
    arm = SimulatedArm(seed=1, faults=SimulatedArmFaults())
    arm._layout_ok = False  # noqa: SLF001 - a dissolved layout before connect
    arm.connect = lambda timeout_s: setattr(arm, "_connected", True)  # type: ignore[method-assign]
    rig = StationRig(arm, TurntableDriver(SimulatedTurntableTransport(seed=1)))
    with pytest.raises(RigError, match="layout_refused"):
        rig.connect()
    assert rig.state is RigState.DISCONNECTED


def test_bad_steps_and_parameters_are_refused() -> None:
    rig = _ready(_rig())
    with pytest.raises(RigError, match="unit_unknown"):
        rig.execute(MotionStep("slider", {"slide_cm": 1.0}))
    with pytest.raises(RigError, match="arm_target_invalid"):
        rig.execute(MotionStep("jib", {"focus_cm": 1.0}))
    with pytest.raises(RigError, match="settle_parameters_invalid"):
        _rig(settle_samples=0)
    with pytest.raises(RigError, match="nothing_to_acknowledge"):
        rig.acknowledge("operator-1")


def test_capture_station_flag_is_off_by_default_and_strict() -> None:
    assert capture_station_enabled({}) is False
    assert capture_station_enabled({"PACKLAB_CAPTURE_STATION_ENABLED": "true"}) is True
    assert capture_station_enabled({"PACKLAB_CAPTURE_STATION_ENABLED": " FALSE "}) is False
    with pytest.raises(ConfigError):
        capture_station_enabled({"PACKLAB_CAPTURE_STATION_ENABLED": "1"})


PLATTER_STEP = MotionStep("platter", {"platter_deg": 90.0})


def test_emergency_stop_requested_as_a_platter_move_begins_latches_both_units() -> None:
    rig = _ready(_rig())
    original = rig.turntable.rotate_to

    def rotate_with_request(angle, *args, **kwargs):
        rig.request_emergency_stop()  # as if pressed on screen while the platter turns
        return original(angle, *args, **kwargs)

    rig.turntable.rotate_to = rotate_with_request  # type: ignore[method-assign]
    with pytest.raises(RigError, match="emergency_stop"):
        rig.execute(PLATTER_STEP)
    assert rig.state is RigState.ESTOP_LATCHED and not rig.homed
    assert rig.turntable.state.value == "ESTOP_LATCHED"


def test_a_request_before_a_step_stops_it_from_starting() -> None:
    rig = _ready(_rig())
    rig.request_emergency_stop()
    with pytest.raises(RigError, match="emergency_stop"):
        rig.execute(PLATTER_STEP)
    assert rig.arm.commands == []  # type: ignore[attr-defined]


def test_disconnect_does_not_clear_a_fault_latch() -> None:
    rig = _ready(_rig(SimulatedArmFaults(stall_on_move=1)))
    with pytest.raises(RigError, match="position_error"):
        rig.execute(JIB_STEP)
    rig.disconnect()
    assert rig.state is RigState.FAULT
    with pytest.raises(RigError, match="motion_refused"):
        rig.connect()
    rig.reset(rig.acknowledge("operator-1"))
    assert rig.state is RigState.DISCONNECTED  # the arm is unlinked: connect first
    rig.connect()
    rig.home()
    rig.execute(JIB_STEP)


def test_unexpected_exceptions_stop_the_units_and_latch_a_fault() -> None:
    rig = _ready(_rig())

    def broken(_targets):
        raise OSError("radio gone")

    rig.arm.send_to = broken  # type: ignore[method-assign]
    with pytest.raises(RigError, match="unexpected_OSError"):
        rig.execute(JIB_STEP)
    assert rig.state is RigState.FAULT
    assert [e["event"] for e in rig.log][-2:] == ["stop", "fault"]
    rig.acknowledge("operator-1")


def test_connect_passes_its_timeout_to_the_turntable() -> None:
    rig = _rig()
    seen = []
    original = rig.turntable.connect

    def spy(timeout_s=2.0):
        seen.append(timeout_s)
        return original(timeout_s)

    rig.turntable.connect = spy  # type: ignore[method-assign]
    rig.connect(timeout_s=25.0)
    assert seen == [25.0]


def test_home_checks_the_arm_is_at_the_planned_park_pose() -> None:
    rig = _rig()
    rig.connect()
    with pytest.raises(RigError, match="arm_not_at_park"):
        rig.home(park={"jib_tilt_deg": 30.0})
    assert not rig.homed
    rig.home(park={"jib_tilt_deg": 0.0, "head_tilt_deg": 0.0})
    assert rig.homed


def test_blank_operator_id_is_refused() -> None:
    rig = _ready(_rig(SimulatedArmFaults(stall_on_move=1)))
    with pytest.raises(RigError):
        rig.execute(JIB_STEP)
    with pytest.raises(RigError, match="operator_id_invalid"):
        rig.acknowledge("   ")


def test_a_pending_request_blocks_home_and_reset_clears_it() -> None:
    rig = _rig()
    rig.connect()
    rig.request_emergency_stop()
    with pytest.raises(RigError, match="emergency_stop"):
        rig.home()
    assert rig.state is RigState.ESTOP_LATCHED
    rig.reset(rig.acknowledge("operator-1"))
    rig.home()
    rig.execute(JIB_STEP)  # no stale request fires


def test_park_nan_and_control_characters_are_refused() -> None:
    rig = _rig()
    rig.connect()
    with pytest.raises(RigError, match="arm_not_at_park"):
        rig.home(park={"jib_tilt_deg": float("nan")})
    rig.request_emergency_stop()
    with pytest.raises(RigError):
        rig.home()
    with pytest.raises(RigError, match="operator_id_invalid"):
        rig.acknowledge("op\u202eerator")
