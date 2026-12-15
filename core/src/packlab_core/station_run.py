"""PL-0531: run a capture-station recipe on the rig and the camera, shot by shot.

``StationRunner`` walks the ``MotionStep`` list of a PL-0526 ``KinematicPlan`` on a PL-0527
``StationRig``; after every platter step that names a shot (``then_capture``) it takes the
photo with a PL-0528 ``CameraBackend``. It is what the Studio "Capture Station" page drives:

* ``home``; ``run`` (blocking, run it off the UI thread); ``pause``/``stop`` (honoured between
  steps, from any thread); ``request_emergency_stop`` (from any thread: the rig's software
  latch stops the moving unit at its next poll); ``recover`` (acknowledge + reset + home after
  a fault or e-stop) and ``run`` again to continue from the interrupted step.
* Dry run: every move, no photo; it cannot be finished into a package.
* A camera refusal fails that shot only (logged ``shot_attempt_failed``) and the run goes on;
  ``retry`` re-takes one failed shot once the plan has run to its end or was stopped: the arm
  moves to the shot's ring (jib arc checked against the product), the head and platter
  follow, the photo is taken and the jib returns to park.
* ``finish`` writes the station package (PL-0529). Shots still failed are logged
  ``shot_failed``, shots never reached ``shot_skipped``; a package with gaps is written only
  when the operator accepts them (``accept_gaps``), and the PL-0530 build asks again.

PL-0532: a rig fault or e-stop stops every unit, marks the shot being worked on failed (it
is taken again when the run continues) and keeps the run resumable from the last good shot;
``recover`` reconnects a lost link first. Every event, move (target, reported position,
settle time) and photo (SHA-256) is appended to a JSONL audit log beside the run folder
(``<run>.audit.jsonl``).

Software only: proven on the simulated arm, turntable and FakeCamera, not on the real rig
(PL-0533/PL-0534). The software e-stop is not the primary safety; the rig's power cut is.
"""

from __future__ import annotations

import json
import os
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

from packlab_core.camera_backend import CameraBackend, CameraRefusal, CameraSession, CapturedPhoto
from packlab_core.rig_backend import RigError, RigState, SimulatedArm, StationRig
from packlab_core.rig_kinematics import (
    KinematicPlan,
    MotionStep,
    RigKinematicsError,
    StationGeometry,
    check_transit,
)
from packlab_core.station_package import (
    StationDevice,
    StationPhotoRecord,
    write_station_package,
)
from packlab_core.station_recipe import StationShot
from packlab_core.turntable_driver import SimulatedTurntableTransport, TurntableDriver

# A made-up rig for the simulated station (Studio demo, tests): NOT the owner's rig, whose
# geometry is measured in PL-0533 (``source`` then becomes OWNER_MEASURED).
SIMULATED_GEOMETRY = StationGeometry(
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


def simulated_rig(seed: int = 0, *, speed_deg_s: float = 20.0) -> StationRig:
    """A connected rig on the simulated arm and turntable (virtual clocks), parked."""
    park = {"pan_deg": 0.0, "tilt_deg": 0.0, "jib_pan_deg": 0.0}
    park["jib_tilt_deg"] = SIMULATED_GEOMETRY.park_jib_tilt_deg
    arm = SimulatedArm(seed=seed, speed_deg_s=speed_deg_s, start_pose=park)
    rig = StationRig(arm, TurntableDriver(SimulatedTurntableTransport(seed=seed)))
    rig.connect()
    return rig


class ShotState(StrEnum):
    PENDING = "pending"
    DONE = "done"
    FAILED = "failed"


class RunState(StrEnum):
    READY = "ready"
    RUNNING = "running"
    PAUSED = "paused"
    STOPPED = "stopped"
    FAULT = "fault"
    ESTOP = "estop"
    COMPLETE = "complete"  # every step ran (some shots may have failed)
    FINISHED = "finished"  # the package is written


class StationRunError(RuntimeError):
    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code, self.detail = code, detail


@dataclass(slots=True)
class ShotProgress:
    shot: StationShot
    state: ShotState = ShotState.PENDING
    record: StationPhotoRecord | None = None
    error: str = ""
    attempts: int = 0

    @property
    def photo(self) -> CapturedPhoto | None:
        return self.record.photo if self.record else None


@dataclass(slots=True)
class StationRunner:
    rig: StationRig
    camera: CameraBackend | None
    plan: KinematicPlan
    run_dir: Path
    dry_run: bool = False
    settings: Mapping[str, object] = field(default_factory=dict)
    shot_timeout_s: float = 60.0
    on_change: Callable[[], None] | None = None
    clock: Callable[[], float] = time.time
    state: RunState = RunState.READY
    fault_code: str = ""
    shots: list[ShotProgress] = field(default_factory=list)
    log: list[dict[str, object]] = field(default_factory=list)
    _cursor: int = 0
    _prepared: bool = False
    _pause: threading.Event = field(default_factory=threading.Event)
    _stop: threading.Event = field(default_factory=threading.Event)
    _estop: threading.Event = field(default_factory=threading.Event)
    _joints: dict[str, float] = field(default_factory=dict)
    audit_path: Path | None = None  # default: <run_dir>.audit.jsonl (the run folder stays empty)
    audit_error: str = ""
    _rejoin: tuple[MotionStep, ...] = ()  # set by recover, run first on resume
    _rig_seen: int = 0  # rig log records already in the audit log

    def __post_init__(self) -> None:
        if self.camera is None and not self.dry_run:
            raise StationRunError("camera_required")
        self.shots = [ShotProgress(pose.shot) for pose in self.plan.poses]
        if self.audit_path is None:
            self.audit_path = self.run_dir.with_name(self.run_dir.name + ".audit.jsonl")
        rig_log = getattr(self.rig, "log", None)  # audit the rig's records from here on
        self._rig_seen = len(rig_log) if isinstance(rig_log, list) else 0

    # -- helpers ---------------------------------------------------------------------
    def _event(self, event: str, **detail: object) -> None:
        entry = {"event": event, "at": round(self.clock(), 3), **detail}
        self._audit_rig()
        self.log.append(entry)
        self._audit(entry)
        self._changed()

    def _audit_rig(self) -> None:
        """The rig's own records (connect, stop, fault, acknowledge, reset) since the last.

        Its move records are left out: each move is audited with its timing by the runner.
        """
        log = getattr(self.rig, "log", None)
        if not isinstance(log, list):
            return
        at = round(self.clock(), 3)
        for record in log[self._rig_seen :]:
            if record.get("event") == "move":
                continue
            self._audit({**record, "event": f"rig_{record.get('event')}", "at": at})
        self._rig_seen = len(log)

    def record_emergency_stop(self) -> None:
        """The operator latched the rig while nothing ran (page, status bar or Pause key)."""
        if self.state in {RunState.FINISHED, RunState.ESTOP}:
            return
        self.state, self.fault_code = RunState.ESTOP, "emergency_stop"
        self._event("emergency_stop", code="emergency_stop", step=self._cursor, shot_id=None)

    def _audit(self, entry: Mapping[str, object]) -> None:
        """Append one JSON line; a write failure is kept (shown, logged) but stops nothing."""
        assert self.audit_path is not None
        try:
            self.audit_path.parent.mkdir(parents=True, exist_ok=True)
            with self.audit_path.open("a", encoding="utf-8", newline="\n") as handle:
                handle.write(json.dumps(dict(entry), sort_keys=True, default=str) + "\n")
                handle.flush()
                os.fsync(handle.fileno())  # a power cut (the e-stop) must not lose the line
        except OSError as error:
            if not self.audit_error:
                self.audit_error = type(error).__name__
                self.log.append({"event": "audit_write_failed", "error": self.audit_error})

    def _audit_move(self, step: MotionStep, result: object) -> None:
        self._audit(
            {
                "event": "move",
                "at": round(self.clock(), 3),
                "unit": step.unit,
                "target": dict(step.target),
                "reported": dict(getattr(result, "reported", {})),
                "settle_s": round(float(getattr(result, "elapsed_s", 0.0)), 3),
                "samples": getattr(result, "samples", None),
            }
        )

    def _changed(self) -> None:
        if self.on_change is not None:
            self.on_change()

    def _progress(self, shot_id: str) -> ShotProgress:
        for progress in self.shots:
            if progress.shot.shot_id == shot_id:
                return progress
        raise StationRunError("shot_unknown", shot_id)

    @property
    def done(self) -> int:
        return sum(p.state is ShotState.DONE for p in self.shots)

    @property
    def failed(self) -> tuple[str, ...]:
        return tuple(p.shot.shot_id for p in self.shots if p.state is ShotState.FAILED)

    @property
    def steps_left(self) -> int:
        return len(self.plan.steps) - self._cursor

    def _next_shot(self) -> str | None:
        """The shot the plan is working towards: the next capture at or after the cursor."""
        steps = self.plan.steps[self._cursor :]
        return next((s.then_capture for s in steps if s.then_capture), None)

    def _rig_stopped(self, error: RigError, shot_id: str | None) -> None:
        """The rig stopped every unit; mark the shot being worked on failed (retaken on resume).

        ``shot_id`` is that shot: the next capture of the plan, the shot being retried, or
        None (homing) - never a shot that was not being worked on.
        """
        estop = self.rig.state is RigState.ESTOP_LATCHED or error.code == "emergency_stop"
        self.state = RunState.ESTOP if estop else RunState.FAULT
        self.fault_code = error.code
        current = self._progress(shot_id) if shot_id else None
        if current is not None and current.state is not ShotState.DONE:
            current.state, current.error = ShotState.FAILED, error.code
        else:
            current = None
        self._event(
            "emergency_stop" if estop else "fault",
            code=error.code,
            step=self._cursor,
            shot_id=current.shot.shot_id if current else None,
        )

    # -- control (any thread) --------------------------------------------------------
    def pause(self) -> None:
        self._pause.set()

    def stop(self) -> None:
        self._stop.set()

    def request_emergency_stop(self) -> None:
        self._estop.set()
        self.rig.request_emergency_stop()

    # -- run -------------------------------------------------------------------------
    def home(self) -> None:
        if self.state not in {RunState.READY, RunState.PAUSED, RunState.STOPPED}:
            raise StationRunError("home_refused", self.state)
        try:
            self.rig.home({"jib_tilt_deg": self.plan.geometry.park_jib_tilt_deg})
        except RigError as error:
            if self.rig.state in {RigState.FAULT, RigState.ESTOP_LATCHED}:
                self._rig_stopped(error, None)
            raise
        self._event("homed")

    def recover(self, operator_id: str) -> None:
        """After a fault or e-stop: the operator acknowledges, the rig resets and re-homes.

        The arm is not driven to park. When the run resumes, the jib and head first go back to
        the last planned position (so the next photos are taken, and recorded, where the plan
        says); the jib swing from its reading to there, or to the next planned jib target (park
        when none is left) at the start of a run, is checked against the product first. An
        unsafe swing, an unknown position or a failed reconnect latches the rig (FAULT) again:
        move the arm by hand or fix the link, then recover again.
        """
        if self.state not in {RunState.FAULT, RunState.ESTOP}:
            raise StationRunError("nothing_to_recover", self.state)
        latched = {RigState.FAULT, RigState.ESTOP_LATCHED}
        try:
            arm = self.rig.arm.read()
            if (arm.layout or "").lower() != self.rig.arm.expected_layout.lower() or (
                arm.modules_responding is False
            ):
                raise RigError("layout_lost")
            reading = arm.pose.get("jib_tilt_deg")
        except RigError:  # link or layout lost: reconnect (the units were stopped at the fault)
            if self.rig.state in latched:
                self.rig.disconnect()
                self.rig.reset(self.rig.acknowledge(operator_id))
            elif self.rig.state is not RigState.DISCONNECTED:
                self.rig.disconnect()
            try:
                self.rig.connect()
                self._event("reconnected", operator=operator_id)
                reading = self.rig.arm.read().pose.get("jib_tilt_deg")
            except Exception as error:  # the reset above must not leave the rig unlatched
                self._refuse_recover(str(getattr(error, "code", "reconnect_failed")), None)
                raise
        if reading is None:
            self._refuse_recover("arm_position_unknown", None)
            raise StationRunError("arm_position_unknown")
        geometry = self.plan.geometry
        done = self.plan.steps[: self._cursor]
        last = {
            unit: next((s for s in reversed(done) if s.unit == unit), None)
            for unit in ("jib", "head")
        }
        if last["jib"] is None and self._cursor > 0:  # first ring at park: no jib step yet
            last["jib"] = MotionStep(
                "jib", {"jib_tilt_deg": geometry.park_jib_tilt_deg, "jib_pan_deg": 0.0}
            )
        rejoin = tuple(s for s in (last["jib"], last["head"]) if s is not None)
        if last["jib"] is not None:  # mid-run: back to the last planned jib angle
            target = float(last["jib"].target["jib_tilt_deg"])
        else:
            target = next(
                (
                    float(step.target["jib_tilt_deg"])
                    for step in self.plan.steps[self._cursor :]
                    if step.unit == "jib" and "jib_tilt_deg" in step.target
                ),
                geometry.park_jib_tilt_deg,
            )
        try:
            check_transit(geometry, self.plan.product, float(reading), target, "recover")
        except RigKinematicsError as error:
            self._refuse_recover(error.code, float(reading))
            raise
        if self.rig.state in latched:
            self.rig.reset(self.rig.acknowledge(operator_id))
        self.rig.home()
        self._estop.clear()
        self._stop.clear()
        self._rejoin = rejoin
        self.state, self.fault_code = RunState.PAUSED, ""
        self._event("recovered", operator=operator_id)

    def _refuse_recover(self, code: str, jib_tilt_deg: float | None) -> None:
        """Recover refused: the rig stays (or is again) latched, so nothing can move."""
        if self.rig.state is not RigState.ESTOP_LATCHED:
            self.rig.latch_fault(code)
        self.fault_code = code
        self._event("recover_refused", code=code, jib_tilt_deg=jib_tilt_deg)

    def run(self) -> RunState:
        """Run (or continue) the plan; returns when done, paused, stopped or faulted."""
        if self.state not in {RunState.READY, RunState.PAUSED}:
            raise StationRunError("run_refused", self.state)
        if not self.rig.homed:
            raise StationRunError("not_homed")
        self._pause.clear()  # a stop requested meanwhile still ends the run
        if not self.dry_run and not self._prepared:
            assert self.camera is not None
            self.camera.prepare(CameraSession(self.run_dir, dict(self.settings)))
            self._prepared = True
        self.state = RunState.RUNNING
        self._event("run_started" if self._cursor == 0 else "run_resumed", step=self._cursor)
        while self._rejoin:  # after a recover: back where the plan stood, fresh readings
            if self._estop.is_set() or self._stop.is_set():
                break  # the loop below latches or stops
            try:
                result = self.rig.execute(self._rejoin[0])
            except RigError as error:
                self._rig_stopped(error, self._next_shot())
                return self.state
            self._audit_move(self._rejoin[0], result)
            self._joints.update({k: float(v) for k, v in result.reported.items()})
            self._rejoin = self._rejoin[1:]
        while True:
            if self._estop.is_set():  # requested between steps: latch, never just stop
                self.rig.emergency_stop()
                self._rig_stopped(RigError("emergency_stop"), self._next_shot())
                return self.state
            if self._stop.is_set():
                self.rig.stop()
                self.state = RunState.STOPPED
                self._event("run_stopped", step=self._cursor)
                return self.state
            if self._cursor >= len(self.plan.steps):
                break
            if self._pause.is_set():
                self.state = RunState.PAUSED
                self._event("run_paused", step=self._cursor)
                return self.state
            step = self.plan.steps[self._cursor]
            try:
                result = self.rig.execute(step)
            except RigError as error:
                self._rig_stopped(error, self._next_shot())
                return self.state
            self._audit_move(step, result)
            if step.unit != "platter":
                self._joints.update({f"{k}": float(v) for k, v in result.reported.items()})
            self._cursor += 1  # the move is done; a failed photo does not repeat it
            if step.then_capture:
                self._capture(step.then_capture, result.reported.get("platter_deg"))
        self.state = RunState.COMPLETE
        self._event("run_complete", done=self.done, failed=len(self.failed))
        return self.state

    def _capture(self, shot_id: str, platter_reported: float | None) -> None:
        progress = self._progress(shot_id)
        progress.attempts += 1
        if self.dry_run:
            progress.state = ShotState.DONE
            self._event("dry_shot", shot_id=shot_id)
            return
        assert self.camera is not None
        try:
            # PL-0535: a camera that takes station fields (the phone) gets this shot's.
            aim = getattr(self.camera, "set_station_shot", None)
            if callable(aim):
                from packlab_core.camera_backend import StationShotFields

                aim(StationShotFields.from_shot(progress.shot, platter_reported))
            photo = self.camera.shoot(shot_id, self.shot_timeout_s)
        except CameraRefusal as error:
            progress.state, progress.error = ShotState.FAILED, error.code
            self._event("shot_attempt_failed", shot_id=shot_id, code=error.code)
            return
        pose = self.plan.poses[self.shots.index(progress)]
        progress.record = StationPhotoRecord(
            progress.shot,
            photo,
            platter_reported_deg=None if progress.shot.top_down else platter_reported,
            joints_reported=dict(self._joints),
            pose=pose,
        )
        progress.state, progress.error = ShotState.DONE, ""
        self._event(
            "shot_taken", shot_id=shot_id, photo_sha256=photo.sha256, size_bytes=photo.size_bytes
        )

    def retry(self, shot_id: str) -> None:
        """Re-take one failed shot after the plan ran to its end or was stopped."""
        if self.state not in {RunState.COMPLETE, RunState.STOPPED} or self.dry_run:
            raise StationRunError("retry_refused", self.state)
        progress = self._progress(shot_id)
        if progress.state is not ShotState.FAILED:
            raise StationRunError("shot_not_failed", shot_id)
        pose = self.plan.poses[self.shots.index(progress)]
        geometry, product = self.plan.geometry, self.plan.product
        joints = pose.joints
        reading = self.rig.arm.read().pose.get("jib_tilt_deg")
        if reading is None:
            raise StationRunError("arm_position_unknown")
        check_transit(geometry, product, reading, joints.jib_tilt_deg, pose.shot.label)
        check_transit(geometry, product, joints.jib_tilt_deg, geometry.park_jib_tilt_deg, "park")
        steps = (
            MotionStep(
                "jib", {"jib_tilt_deg": joints.jib_tilt_deg, "jib_pan_deg": joints.jib_pan_deg}
            ),
            MotionStep(
                "head", {"head_tilt_deg": joints.head_tilt_deg, "head_pan_deg": joints.head_pan_deg}
            ),
            MotionStep("platter", {"platter_deg": pose.shot.platter_deg}, then_capture=shot_id),
            MotionStep("jib", {"jib_tilt_deg": geometry.park_jib_tilt_deg, "jib_pan_deg": 0.0}),
        )
        state = self.state
        self.state = RunState.RUNNING
        self._event("retry_started", shot_id=shot_id)
        try:
            for step in steps:
                result = self.rig.execute(step)
                self._audit_move(step, result)
                if step.unit != "platter":
                    self._joints.update({k: float(v) for k, v in result.reported.items()})
                if step.then_capture:
                    self._capture(shot_id, result.reported.get("platter_deg"))
        except RigError as error:
            self._rig_stopped(error, shot_id)
            return
        self.state = state

    def finish(
        self,
        destination: Path,
        *,
        capture_id: str,
        device: StationDevice,
        rig_info: Mapping[str, object] | None = None,
        accept_gaps: bool = False,
    ) -> Path:
        """Write the package; refuses a dry run, a running run and unaccepted gaps."""
        if self.dry_run:
            raise StationRunError("dry_run_has_no_photos")
        if self.state not in {RunState.COMPLETE, RunState.STOPPED}:
            raise StationRunError("finish_refused", self.state)
        missing = [p for p in self.shots if p.state is not ShotState.DONE]
        if missing and not accept_gaps:
            raise StationRunError("run_has_gaps", f"{len(missing)} of {len(self.shots)}")
        if len(missing) == len(self.shots):
            raise StationRunError("run_has_no_photos")
        log = list(self.log)
        for progress in missing:
            event = "shot_failed" if progress.state is ShotState.FAILED else "shot_skipped"
            entry: dict[str, object] = {
                "event": event,
                "shot_id": progress.shot.shot_id,
                "code": progress.error,
            }
            log.append(entry)
            self._audit({**entry, "at": round(self.clock(), 3)})
        records = [p.record for p in self.shots if p.record is not None]
        package = write_station_package(
            destination,
            capture_id=capture_id,
            recipe=self.plan.recipe,
            device=device,
            records=records,
            settings=self.settings,
            target_height_mm=self.plan.product.target_height_mm,
            rig=rig_info,
            run_log=log,
            allow_gaps=bool(missing),
        )
        if self.camera is not None:
            self.camera.finish()
        self.state = RunState.FINISHED
        self.log = log
        self._event("finished", package=package.name, gaps=len(missing))
        return package


__all__ = [
    "SIMULATED_GEOMETRY",
    "RunState",
    "ShotProgress",
    "ShotState",
    "StationRunError",
    "StationRunner",
    "simulated_rig",
]
