"""PL-0532: injected faults on the simulated station (SYNTHETIC arm, turntable and cameras).

Every fault must stop the units, mark the shot being worked on failed, and leave a run that
continues from the last good shot after the operator recovers.
"""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path

import cv2
import numpy as np
import pytest

from packlab_core import station_run
from packlab_core.camera_backend import FakeCamera, HotFolderCamera
from packlab_core.rig_backend import RigError, SimulatedArm, SimulatedArmFaults, StationRig
from packlab_core.rig_kinematics import ProductEnvelope, RigKinematicsError, plan_station_run
from packlab_core.station_build import read_station_run
from packlab_core.station_package import StationDevice
from packlab_core.station_recipe import StationRecipe
from packlab_core.station_run import SIMULATED_GEOMETRY, RunState, ShotState, StationRunner
from packlab_core.turntable_driver import (
    SimulatedFaults,
    SimulatedTurntableTransport,
    TurntableDriver,
)

BOTTLE = ProductEnvelope(radius_mm=80.0, height_mm=400.0)
SMALL = StationRecipe.create((20.0, 40.0), 4)  # 2 rings x 4 stops + top-down
CAMERA = StationDevice("camera", "Simulated camera (SYNTHETIC)", make="PackLab")
PARK = {
    "pan_deg": 0.0,
    "tilt_deg": 0.0,
    "jib_pan_deg": 0.0,
    "jib_tilt_deg": SIMULATED_GEOMETRY.park_jib_tilt_deg,
}


def _rig(arm_faults=SimulatedArmFaults(), table_faults=SimulatedFaults()) -> StationRig:
    arm = SimulatedArm(seed=3, faults=arm_faults, start_pose=PARK)
    table = TurntableDriver(SimulatedTurntableTransport(seed=3, faults=table_faults))
    rig = StationRig(arm, table)
    rig.connect()
    return rig


def _runner(tmp_path: Path, rig: StationRig, camera=None, plan=None) -> StationRunner:
    plan = plan or plan_station_run(SMALL, SIMULATED_GEOMETRY, BOTTLE)
    runner = StationRunner(rig, camera or FakeCamera(seed=1), plan, tmp_path / "run")
    runner.home()
    return runner


def _resume_to_the_end(runner: StationRunner) -> None:
    runner.recover("operator-1")
    assert runner.run() is RunState.COMPLETE
    assert runner.done == len(runner.shots) and runner.failed == ()


@pytest.mark.parametrize(
    ("arm_faults", "table_faults", "code"),
    [
        (SimulatedArmFaults(disconnect_on_move=3), SimulatedFaults(), "not_connected"),
        (SimulatedArmFaults(stuck_moving_on_move=3), SimulatedFaults(), "settle_timeout"),
        (SimulatedArmFaults(stall_on_move=3), SimulatedFaults(), "position_error"),
        (SimulatedArmFaults(layout_lost_on_move=3), SimulatedFaults(), "layout_lost"),
        (SimulatedArmFaults(), SimulatedFaults(stall_on_move=3), "turntable_"),
    ],
    ids=["ble-drop", "settle-timeout", "position-error", "layout-lost", "turntable-jam"],
)
def test_a_motion_fault_stops_marks_the_shot_and_resumes(
    tmp_path: Path, arm_faults, table_faults, code
) -> None:
    rig = _rig(arm_faults, table_faults)
    runner = _runner(tmp_path, rig)
    assert runner.run() is RunState.FAULT
    assert runner.fault_code.startswith(code) and rig.state.value == "FAULT"
    assert not rig.homed  # nothing moves until the operator recovers
    failed = [p for p in runner.shots if p.state is ShotState.FAILED]
    assert len(failed) == 1 and failed[0].error.startswith(code)
    good = runner.done
    _resume_to_the_end(runner)
    assert runner.done > good
    events = [e["event"] for e in runner.log]
    assert "fault" in events and "recovered" in events
    if code in {"not_connected", "layout_lost"}:
        assert "reconnected" in events


def test_a_unit_held_by_another_program_is_refused_on_connect() -> None:
    arm = SimulatedArm(seed=1, faults=SimulatedArmFaults(busy_on_connect=True), start_pose=PARK)
    rig = StationRig(arm, TurntableDriver(SimulatedTurntableTransport(seed=1)))
    with pytest.raises(RigError) as refused:
        rig.connect()
    assert refused.value.code == "sdk_already_connected" and rig.state.value == "DISCONNECTED"


def test_low_battery_stops_before_a_move_until_it_is_changed(tmp_path: Path) -> None:
    rig = _rig(SimulatedArmFaults(low_battery_from_move=4))
    runner = _runner(tmp_path, rig)
    assert runner.run() is RunState.FAULT and runner.fault_code == "battery_low"
    moves = len(rig.arm.commands)
    failed = runner.failed
    assert len(failed) == 1
    runner.recover("operator-1")
    assert runner.run() is RunState.FAULT  # still low: refused again before moving
    assert len(rig.arm.commands) == moves
    assert runner.failed == failed  # V01 F1: the same shot, no shot that was never tried
    rig.arm._faults = SimulatedArmFaults()  # the battery is changed
    _resume_to_the_end(runner)


def _jpeg(path: Path) -> None:
    ok, data = cv2.imencode(".jpg", np.full((48, 64, 3), 128, np.uint8))
    assert ok
    path.write_bytes(data.tobytes())


def test_a_missing_photo_fails_only_that_shot_and_retry_takes_it(tmp_path: Path) -> None:
    watch = tmp_path / "watch"
    watch.mkdir()
    fired: list[int] = []
    missing = {2}

    def trigger() -> None:
        fired.append(len(fired) + 1)
        if len(fired) not in missing:
            _jpeg(watch / f"IMG_{len(fired):04d}.JPG")

    clock = [0.0]

    def sleeper(seconds: float) -> None:
        clock[0] += seconds

    camera = HotFolderCamera(watch, trigger=trigger, clock=lambda: clock[0], sleeper=sleeper)
    runner = _runner(tmp_path, _rig(), camera)
    assert runner.run() is RunState.COMPLETE
    assert runner.failed == (runner.shots[1].shot.shot_id,)
    assert runner.shots[1].error == "photo_missing"
    runner.retry(runner.shots[1].shot.shot_id)
    assert runner.failed == () and runner.done == len(runner.shots)


def test_stop_during_a_move_ends_after_it_with_the_units_still(tmp_path: Path) -> None:
    runner = _runner(tmp_path, _rig())
    runner.on_change = lambda: runner.done == 2 and runner.stop()
    assert runner.run() is RunState.STOPPED
    assert runner.rig.state.value == "IDLE" and runner.done == 2
    assert not runner.rig.arm.read().moving


def test_e_stop_asked_while_rejoining_with_no_steps_left_still_latches(tmp_path: Path) -> None:
    runner = _runner(tmp_path, _rig())
    assert runner.run() is RunState.COMPLETE
    runner.rig.emergency_stop()  # the page's idle e-stop on a finished plan
    runner.record_emergency_stop()
    runner.recover("operator-1")
    runner.request_emergency_stop()
    assert runner.run() is RunState.ESTOP  # V03 L1: not "complete"


def test_a_first_ring_at_park_is_rejoined_at_park(tmp_path: Path) -> None:
    plan = plan_station_run(SMALL, SIMULATED_GEOMETRY, BOTTLE)
    first_jib = next(i for i, s in enumerate(plan.steps) if s.unit == "jib")
    steps = plan.steps[:first_jib] + plan.steps[first_jib + 1 :]  # ring 1 shot from park
    runner = _runner(tmp_path, _rig(), plan=dataclasses.replace(plan, steps=steps))

    def estop_after_first_shot() -> None:
        if runner.done == 1 and runner.state is RunState.RUNNING:
            runner.request_emergency_stop()

    runner.on_change = estop_after_first_shot
    assert runner.run() is RunState.ESTOP
    runner.on_change = None
    runner.rig.arm._pose["jib_tilt_deg"] = 20.0  # moved by hand
    runner.recover("operator-1")
    assert runner._rejoin[0].target["jib_tilt_deg"] == SIMULATED_GEOMETRY.park_jib_tilt_deg


def test_audit_log_records_moves_and_photo_hashes(tmp_path: Path) -> None:
    runner = _runner(tmp_path, _rig())
    assert runner.run() is RunState.COMPLETE
    package = runner.finish(tmp_path / "run.packscan", capture_id="station-audit", device=CAMERA)
    lines = [json.loads(line) for line in runner.audit_path.read_text("utf-8").splitlines()]
    moves = [e for e in lines if e["event"] == "move"]
    assert {m["unit"] for m in moves} == {"jib", "head", "platter"}
    assert all(m["reported"] and m["settle_s"] >= 0 and m["target"] for m in moves)
    taken = {e["shot_id"]: e["photo_sha256"] for e in lines if e["event"] == "shot_taken"}
    run = read_station_run(package)
    assert run is not None and len(taken) == len(run.shots) == len(runner.shots)
    assert all(len(digest) == 64 for digest in taken.values())
    assert runner.audit_path.parent == tmp_path and runner.audit_error == ""


def _missing_second_photo(tmp_path: Path) -> HotFolderCamera:
    watch = tmp_path / "watch"
    watch.mkdir()
    fired: list[int] = []
    clock = [0.0]

    def trigger() -> None:
        fired.append(len(fired) + 1)
        if len(fired) != 2:
            _jpeg(watch / f"IMG_{len(fired):04d}.JPG")

    def sleeper(seconds: float) -> None:
        clock[0] += seconds

    return HotFolderCamera(watch, trigger=trigger, clock=lambda: clock[0], sleeper=sleeper)


def test_a_fault_during_retry_marks_only_the_retried_shot(tmp_path: Path) -> None:
    rig = _rig()
    runner = _runner(tmp_path, rig, _missing_second_photo(tmp_path))
    assert runner.run() is RunState.COMPLETE
    retried = runner.shots[1].shot.shot_id
    assert runner.failed == (retried,)
    rig.arm._faults = SimulatedArmFaults(disconnect_on_move=rig.arm._moves + 1)
    runner.retry(retried)
    assert runner.state is RunState.FAULT
    assert runner.failed == (retried,) and runner.shots[1].error == "not_connected"
    assert runner.log[-1]["shot_id"] == retried  # V01 F1: not an untouched shot
    rig.arm._faults = SimulatedArmFaults()
    runner.recover("operator-1")
    assert runner.run() is RunState.COMPLETE
    runner.retry(retried)
    assert runner.failed == () and runner.done == len(runner.shots)


def test_a_refused_recover_leaves_the_rig_latched(tmp_path: Path, monkeypatch) -> None:
    rig = _rig(SimulatedArmFaults(disconnect_on_move=3))
    runner = _runner(tmp_path, rig)
    assert runner.run() is RunState.FAULT

    def unsafe(*args, **kwargs) -> None:
        raise RigKinematicsError("transit_collision", "recover")

    monkeypatch.setattr(station_run, "check_transit", unsafe)
    with pytest.raises(RigKinematicsError):
        runner.recover("operator-1")  # reconnected, then the swing is refused
    assert rig.state.value == "FAULT" and not rig.homed  # V01 F2: latched again
    assert rig.fault_code == "transit_collision" and runner.state is RunState.FAULT
    with pytest.raises(RigError):
        rig.home()
    monkeypatch.undo()
    _resume_to_the_end(runner)


def test_a_failed_reconnect_leaves_the_rig_latched(tmp_path: Path) -> None:
    rig = _rig(SimulatedArmFaults(disconnect_on_move=3))
    runner = _runner(tmp_path, rig)
    assert runner.run() is RunState.FAULT
    rig.arm._faults = SimulatedArmFaults(busy_on_connect=True)  # the edelkrone app took it
    with pytest.raises(RigError) as refused:
        runner.recover("operator-1")
    assert refused.value.code == "sdk_already_connected"
    assert rig.state.value == "FAULT" and not rig.homed
    assert runner.log[-1]["event"] == "recover_refused"
    rig.arm._faults = SimulatedArmFaults()
    _resume_to_the_end(runner)


def test_an_operator_e_stop_while_idle_and_the_recover_are_audited(tmp_path: Path) -> None:
    rig = _rig()
    runner = _runner(tmp_path, rig)
    runner.on_change = lambda: runner.done == 2 and runner.pause()
    assert runner.run() is RunState.PAUSED
    runner.on_change = None
    rig.emergency_stop()  # the status-bar button or the Pause key, nothing running
    runner.record_emergency_stop()
    assert runner.state is RunState.ESTOP
    _resume_to_the_end(runner)
    assert runner.audit_path is not None
    events = [
        json.loads(line)["event"] for line in runner.audit_path.read_text("utf-8").splitlines()
    ]
    paused = events.index("run_paused")
    order = ["emergency_stop", "rig_acknowledge", "rig_reset", "recovered", "run_complete"]
    positions = [events.index(event, paused) for event in order]
    assert positions == sorted(positions)
    assert "rig_emergency_stop" in events


def test_an_unexpected_error_while_reconnecting_leaves_the_rig_latched(
    tmp_path: Path, monkeypatch
) -> None:
    rig = _rig(SimulatedArmFaults(disconnect_on_move=3))
    runner = _runner(tmp_path, rig)
    assert runner.run() is RunState.FAULT

    def radio_gone(self, timeout_s: float) -> None:
        raise OSError("Bluetooth radio off")

    monkeypatch.setattr(SimulatedArm, "connect", radio_gone)
    with pytest.raises(OSError):
        runner.recover("operator-1")
    assert rig.state.value == "FAULT" and rig.fault_code == "reconnect_failed"  # V02 N1
    monkeypatch.undo()
    _resume_to_the_end(runner)
    events = [
        json.loads(line)["event"] for line in runner.audit_path.read_text("utf-8").splitlines()
    ]
    assert "rig_move" not in events  # V02 N3: moves are audited once, by the runner
