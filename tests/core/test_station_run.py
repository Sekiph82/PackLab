"""PL-0531: running a station recipe on the simulated rig with FakeCamera (SYNTHETIC)."""

from __future__ import annotations

import json
import threading
import zipfile
from pathlib import Path

import pytest

from packlab_core.camera_backend import CameraRefusal, FakeCamera
from packlab_core.rig_kinematics import ProductEnvelope, RigKinematicsError, plan_station_run
from packlab_core.station_build import check_station_build, read_station_run
from packlab_core.station_package import StationDevice
from packlab_core.station_recipe import StationRecipe, owner_recipe
from packlab_core.station_run import (
    SIMULATED_GEOMETRY,
    RunState,
    ShotState,
    StationRunError,
    StationRunner,
    simulated_rig,
)

BOTTLE = ProductEnvelope(radius_mm=80.0, height_mm=400.0)
CAMERA = StationDevice("camera", "EOS R6 Mark II", make="Canon")
SMALL = StationRecipe.create((20.0, 40.0), 4)  # 2 rings x 4 stops + top-down


class FlakyCamera(FakeCamera):
    """FakeCamera that refuses the named shots once."""

    def __init__(self, refuse: set[str], **kwargs) -> None:
        super().__init__(**kwargs)
        self.refuse = set(refuse)

    def shoot(self, shot_id: str, timeout_s: float):
        if shot_id in self.refuse:
            self.refuse.discard(shot_id)
            raise CameraRefusal("camera_busy", shot_id)
        return super().shoot(shot_id, timeout_s)


def _runner(tmp_path: Path, recipe: StationRecipe = SMALL, camera=None, **kwargs) -> StationRunner:
    plan = plan_station_run(recipe, SIMULATED_GEOMETRY, BOTTLE)
    camera = camera if camera is not None else FakeCamera(seed=1)
    runner = StationRunner(simulated_rig(), camera, plan, tmp_path / "run", **kwargs)
    runner.home()
    return runner


def test_owner_recipe_runs_and_finishes_into_a_buildable_package(tmp_path: Path) -> None:
    runner = _runner(tmp_path, owner_recipe())
    assert runner.run() is RunState.COMPLETE
    assert runner.done == 81 and runner.failed == ()
    package = runner.finish(tmp_path / "run.packscan", capture_id="station-owner", device=CAMERA)
    assert runner.state is RunState.FINISHED
    run = read_station_run(package)
    assert run is not None and len(run.shots) == 81 and len(run.priors()) == 81
    assert check_station_build(run)["station_partial_accepted"] is False
    events = [entry["event"] for entry in runner.log]
    assert events[:3] == ["homed", "run_started", "shot_taken"] and events[-1] == "finished"


def test_pause_resume_and_stop_are_honoured_between_steps(tmp_path: Path) -> None:
    runner = _runner(tmp_path)
    taken: list[int] = []

    def watch() -> None:
        taken.append(runner.done)
        if runner.done == 3 and not runner._pause.is_set() and len(taken) < 50:
            runner.pause()

    runner.on_change = watch
    assert runner.run() is RunState.PAUSED and runner.done == 3
    runner.on_change = None
    runner.stop()  # stop requested while paused: the next run returns at once
    assert runner.run() is RunState.STOPPED and runner.done == 3
    with pytest.raises(StationRunError) as caught:
        runner.run()
    assert caught.value.code == "run_refused"
    with pytest.raises(StationRunError) as caught:
        runner.finish(tmp_path / "x.packscan", capture_id="station-x", device=CAMERA)
    assert caught.value.code == "run_has_gaps"
    package = runner.finish(
        tmp_path / "x.packscan", capture_id="station-x", device=CAMERA, accept_gaps=True
    )
    with zipfile.ZipFile(package) as archive:
        record = json.loads(archive.read("metadata/station.json"))
    skipped = [e for e in record["run_log"] if e["event"] == "shot_skipped"]
    assert len(skipped) == SMALL.shot_count - 3
    run = read_station_run(package)
    assert run is not None and run.missing_shots == SMALL.shot_count - 3
    assert len(run.failed_shots) == SMALL.shot_count - 3  # the build asks before building


def test_a_refused_shot_fails_alone_and_can_be_retaken(tmp_path: Path) -> None:
    shots = SMALL.shots()
    camera = FlakyCamera({shots[1].shot_id, shots[5].shot_id}, seed=2)
    runner = _runner(tmp_path, camera=camera)
    assert runner.run() is RunState.COMPLETE
    assert runner.failed == (shots[1].shot_id, shots[5].shot_id)
    assert runner.shots[1].error == "camera_busy"
    runner.retry(shots[5].shot_id)  # another ring: the jib goes there and back to park
    assert runner.state is RunState.COMPLETE and runner.failed == (shots[1].shot_id,)
    with pytest.raises(StationRunError):
        runner.retry(shots[0].shot_id)  # not failed
    runner.retry(shots[1].shot_id)
    assert runner.failed == () and runner.shots[1].attempts == 2
    package = runner.finish(tmp_path / "r.packscan", capture_id="station-r", device=CAMERA)
    run = read_station_run(package)
    assert run is not None and run.failed_shots == () and run.missing_shots == 0
    assert runner.rig.arm.read().pose["jib_tilt_deg"] == pytest.approx(0.0, abs=0.5)


def test_emergency_stop_latches_and_recovers_to_continue(tmp_path: Path) -> None:
    runner = _runner(tmp_path)

    def watch() -> None:
        if runner.done == 2 and runner.state is RunState.RUNNING:
            runner.request_emergency_stop()

    runner.on_change = watch
    assert runner.run() is RunState.ESTOP and runner.fault_code == "emergency_stop"
    runner.on_change = None
    with pytest.raises(StationRunError):
        runner.run()  # latched
    runner.recover("operator-1")
    assert runner.state is RunState.PAUSED
    assert runner.run() is RunState.COMPLETE and runner.done == SMALL.shot_count
    events = [e["event"] for e in runner.log]
    assert "emergency_stop" in events and "recovered" in events


def test_emergency_stop_from_another_thread_reaches_a_moving_unit(tmp_path: Path) -> None:
    runner = _runner(tmp_path, owner_recipe())
    started = threading.Event()
    runner.on_change = lambda: started.set() if runner.done >= 1 else None
    worker = threading.Thread(target=runner.run)
    worker.start()
    assert started.wait(30)
    runner.request_emergency_stop()
    worker.join(60)
    assert not worker.is_alive()
    assert runner.state is RunState.ESTOP  # nothing called stop: an e-stop must latch
    assert runner.done < 81


def test_dry_run_moves_without_photos_and_cannot_be_finished(tmp_path: Path) -> None:
    plan = plan_station_run(SMALL, SIMULATED_GEOMETRY, BOTTLE)
    runner = StationRunner(simulated_rig(), None, plan, tmp_path / "dry", dry_run=True)
    runner.home()
    assert runner.run() is RunState.COMPLETE
    assert all(p.state is ShotState.DONE and p.photo is None for p in runner.shots)
    assert not (tmp_path / "dry").exists()
    with pytest.raises(StationRunError) as caught:
        runner.finish(tmp_path / "d.packscan", capture_id="station-d", device=CAMERA)
    assert caught.value.code == "dry_run_has_no_photos"
    with pytest.raises(StationRunError):
        StationRunner(simulated_rig(), None, plan, tmp_path / "x")  # a real run needs a camera


def test_run_refuses_without_homing(tmp_path: Path) -> None:
    plan = plan_station_run(SMALL, SIMULATED_GEOMETRY, BOTTLE)
    runner = StationRunner(simulated_rig(), FakeCamera(seed=1), plan, tmp_path / "run")
    with pytest.raises(StationRunError) as caught:
        runner.run()
    assert caught.value.code == "not_homed"


def test_recover_checks_the_swing_from_where_the_arm_stands(tmp_path: Path, monkeypatch) -> None:
    from packlab_core import station_run

    runner = _runner(tmp_path)
    runner.request_emergency_stop()
    assert runner.run() is RunState.ESTOP
    first_jib = next(s.target["jib_tilt_deg"] for s in runner.plan.steps if s.unit == "jib")
    runner.rig.arm._pose["jib_tilt_deg"] = 100.0  # left far off the plan (moved by hand)
    swings: list[tuple[float, float]] = []

    def unsafe(geometry, product, start, end, label):
        swings.append((start, end))
        raise RigKinematicsError("transit_too_close", label)

    monkeypatch.setattr(station_run, "check_transit", unsafe)
    with pytest.raises(RigKinematicsError):
        runner.recover("operator-1")
    assert len(swings) == 1 and swings[0][1] == first_jib
    assert swings[0][0] == pytest.approx(100.0, abs=0.1)  # the reading, with sensor noise
    assert runner.state is RunState.ESTOP and runner.rig.state.value == "ESTOP_LATCHED"
    monkeypatch.undo()
    runner.rig.arm._pose["jib_tilt_deg"] = SIMULATED_GEOMETRY.park_jib_tilt_deg
    runner.recover("operator-1")
    assert runner.state is RunState.PAUSED
    assert runner.run() is RunState.COMPLETE


def test_resume_after_recover_returns_to_the_planned_ring_first(tmp_path: Path) -> None:
    runner = _runner(tmp_path)

    def estop_after_first_shot() -> None:
        if runner.done == 1 and runner.state is RunState.RUNNING:
            runner.request_emergency_stop()

    runner.on_change = estop_after_first_shot
    assert runner.run() is RunState.ESTOP
    runner.on_change = None
    first = runner.plan.poses[0].joints.jib_tilt_deg
    runner.rig.arm._pose["jib_tilt_deg"] = first + 25.0  # moved by hand inside the ring
    runner.recover("operator-1")
    at_shot: dict[str, float] = {}
    shoot = runner.camera.shoot

    def shoot_and_read(shot_id: str, timeout_s: float):
        at_shot[shot_id] = runner.rig.arm.read().pose["jib_tilt_deg"]
        return shoot(shot_id, timeout_s)

    runner.camera.shoot = shoot_and_read
    assert runner.run() is RunState.COMPLETE
    second = runner.shots[1]
    assert at_shot[second.shot.shot_id] == pytest.approx(first, abs=0.5)  # where the arm was
    assert second.shot.ring_index == runner.shots[0].shot.ring_index  # same ring, no jib step
    assert second.record is not None
    assert second.record.joints_reported["jib_tilt_deg"] == pytest.approx(first, abs=0.5)
