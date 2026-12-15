"""PL-0527: capture station rig control (software half; no real device is validated).

``StationRig`` runs the ``MotionStep`` sequence of a PL-0526 ``KinematicPlan`` on two units:

* the arm unit (jib + pan/tilt head; for edelkrone two separate SDK connections, since SDK
  0.1 has no jib-under-head set for a JibPLUS v2) behind the small ``ArmUnit`` protocol;
* the turntable through the existing PL-0425 ``TurntableDriver`` state machine.

One unit moves at a time. A move is settled only when the unit reports idle AND every commanded
axis is within tolerance for N consecutive readings (the PL-0425 rule). Anything unexpected
(lost link, lost or changed layout where the unit reports one, timeout, position error,
turntable fault) stops both units
and latches a FAULT; an emergency stop latches ESTOP. Either latch refuses all motion until an
operator acknowledges, ``reset`` clears it and the rig is homed again. Stored device poses are
never used.

Safety: the e-stop here is a SOFTWARE latch. The edelkrone SDK's ``stop()`` itself takes about
0.6-1.3 s, and a move to a pose or angle continues to completion if the link is lost (vendor
confirmed), so adapters stop every unit before closing its link. The primary
safety is a physical power cut on the rig supply that does not depend on this computer
(PL-0532). Feature flag ``PACKLAB_CAPTURE_STATION_ENABLED`` (default off) gates real devices.
"""

from __future__ import annotations

import math
import os
import random
import re
import secrets
import threading
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Final, NoReturn, Protocol

from packlab_core.config import ConfigError
from packlab_core.rig_kinematics import MotionStep
from packlab_core.turntable_driver import TurntableDriver

RIG_BACKEND_CONTRACT: Final = "packlab.station-rig-backend.v1"
CAPTURE_STATION_FLAG_ENV: Final = "PACKLAB_CAPTURE_STATION_ENABLED"
LIMITATIONS: Final = (
    "SOFTWARE_ESTOP_ONLY: the physical power cut on the rig supply is the primary safety",
    "SDK_STOP_LATENCY: edelkrone stop() takes about 0.6-1.3 s",
    "NO_REAL_DEVICE_VALIDATED: behaviour on the owner's rig is accepted in PL-0533/PL-0534",
)

# Plan (PL-0526) joint names -> edelkrone RigPose axis names.
_ARM_AXES: Final[Mapping[str, str]] = {
    "jib_tilt_deg": "jib_tilt_deg",
    "jib_pan_deg": "jib_pan_deg",
    "head_tilt_deg": "tilt_deg",
    "head_pan_deg": "pan_deg",
}


def capture_station_enabled(env: Mapping[str, str] | None = None) -> bool:
    """Feature flag, default off; strict ``true``/``false`` like ``packlab_core.config``."""
    raw = (os.environ if env is None else env).get(CAPTURE_STATION_FLAG_ENV)
    if raw is None:
        return False
    value = raw.strip().lower()
    if value not in {"true", "false"}:
        raise ConfigError(f"{CAPTURE_STATION_FLAG_ENV} must be 'true' or 'false'")
    return value == "true"


_OPERATOR = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,63}")  # as the turntable driver


class RigState(StrEnum):
    DISCONNECTED = "DISCONNECTED"
    IDLE = "IDLE"
    MOVING = "MOVING"
    FAULT = "FAULT"
    ESTOP_LATCHED = "ESTOP_LATCHED"


class RigError(RuntimeError):
    """A refused or failed rig command; ``code`` names why."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code
        self.detail = detail


@dataclass(frozen=True, slots=True)
class ArmReading:
    moving: bool
    pose: Mapping[str, float | None]
    layout: str | None
    modules_responding: bool | None
    battery_percent: float | None = None  # lowest unit; None on mains power or not reported


class ArmUnit(Protocol):
    """The jib + head, seen as one unit (one or several links). Raises ``RigError`` on link faults."""

    expected_layout: str

    def connect(self, timeout_s: float) -> None: ...
    def disconnect(self) -> None: ...
    def send_to(self, targets: Mapping[str, float]) -> None: ...
    def read(self) -> ArmReading: ...
    def stop(self) -> None: ...
    def now(self) -> float: ...
    def sleep(self, seconds: float) -> None: ...


@dataclass(frozen=True, slots=True)
class StepResult:
    unit: str
    target: Mapping[str, float]
    reported: Mapping[str, float]
    samples: int
    elapsed_s: float


@dataclass(slots=True)
class StationRig:
    arm: ArmUnit
    turntable: TurntableDriver
    # The SDK's own arrival check for jib moves is about 0.4 deg; settle within that.
    tolerance_deg: float = 0.4
    settle_samples: int = 5
    poll_s: float = 0.05
    move_timeout_s: float = 60.0
    # A unit may report idle and off target before its move starts (move.to returns once the
    # commands are sent); position_error only counts readings after this grace period.
    start_grace_s: float = 3.5  # SDK README: start 1.4 s after the command, 3.2 s with Stable Start
    turntable_stop_timeout_s: float = 3.0  # SDK stop() alone takes about 0.6-1.3 s
    # PL-0532: no step starts below this battery level (units on batteries; None = mains).
    min_battery_percent: float = 20.0
    state: RigState = RigState.DISCONNECTED
    homed: bool = False
    fault_code: str | None = None
    log: list[dict[str, object]] = field(default_factory=list)
    _token: str | None = None
    _linked: bool = False
    _estop_request: threading.Event = field(default_factory=threading.Event)

    def __post_init__(self) -> None:
        if not 0.0 < self.tolerance_deg <= 5.0 or not 1 <= self.settle_samples <= 100:
            raise RigError("settle_parameters_invalid")
        if not 0.0 < self.poll_s <= 1.0 or not 0.0 < self.move_timeout_s <= 600.0:
            raise RigError("timing_parameters_invalid")
        if (
            not 0.0 <= self.start_grace_s <= 30.0
            or not 0.5 <= self.turntable_stop_timeout_s <= 30.0
            or not 0.0 <= self.min_battery_percent <= 100.0
        ):
            raise RigError("timing_parameters_invalid")

    # -- lifecycle -------------------------------------------------------------------
    def connect(self, timeout_s: float = 30.0) -> None:
        """Connect both units. Refused while a FAULT or ESTOP latch is set (reset first)."""
        if self.state is not RigState.DISCONNECTED:
            raise RigError("already_connected" if self._linked else "motion_refused", self.state)
        try:
            self.arm.connect(timeout_s)
            self._check_layout(self.arm.read())
        except RigError as error:
            self.arm.disconnect()
            raise RigError(error.code, error.detail) from error
        if self.turntable.state.value == "DISCONNECTED":
            result = self.turntable.connect(timeout_s)
            if not result.ok:
                self.arm.disconnect()
                raise RigError("turntable_" + (result.reason_code or "connect_failed"))
        self._linked = True
        self.state, self.homed = RigState.IDLE, False
        self._record("connect", ok=True)

    def disconnect(self) -> None:
        """Stop and unlink. A FAULT or ESTOP latch survives the disconnect."""
        self.stop()
        try:
            self.arm.disconnect()  # the turntable driver keeps its own link state
        finally:  # the adapter closed its links even when it raised: never stay "linked"
            self._linked = False
            if self.state not in {RigState.ESTOP_LATCHED, RigState.FAULT}:
                self.state = RigState.DISCONNECTED
            self.homed = False
        self._record("disconnect", ok=True)

    def home(self, park: Mapping[str, float] | None = None) -> None:
        """Home the platter; check the arm reports a trusted position at the park pose.

        ``park`` (plan joint names) is where the PL-0526 plan's first transit starts; the arm
        is never driven there from an unknown pose, the operator parks it.
        """
        self._require_idle(require_homed=False)
        self._honour_estop()
        with self._guard():
            result = self.turntable.home()
            if not result.ok:
                self._fault("turntable_" + (result.reason_code or "home_failed"))
            reading = self._read_arm()
            if any(reading.pose.get(axis) is None for axis in ("jib_tilt_deg", "tilt_deg")):
                self._fault("arm_position_unknown")
            for key, wanted in (park or {}).items():
                got = reading.pose.get(_ARM_AXES.get(key, key))
                wanted = float(wanted)
                if (
                    got is None
                    or not math.isfinite(wanted)
                    or abs(got - wanted) > max(1.0, self.tolerance_deg)
                ):
                    raise RigError("arm_not_at_park", key)
        self.homed = True
        self._record("home", ok=True)

    # -- motion ----------------------------------------------------------------------
    def execute(self, step: MotionStep) -> StepResult:
        self._require_idle(require_homed=True)
        self._honour_estop()
        if step.unit not in {"platter", "jib", "head"}:
            raise RigError("unit_unknown", step.unit)
        with self._guard():
            battery = self._read_arm().battery_percent
            # a NaN reading is no reading of a charged battery: refused like a low one
            if battery is not None and not battery >= self.min_battery_percent:
                self._fault("battery_low")  # before the move: change or charge, then recover
            if step.unit == "platter":
                return self._move_platter(step)
            return self._move_arm(step)

    def _move_platter(self, step: MotionStep) -> StepResult:
        target = float(step.target["platter_deg"])
        self.state = RigState.MOVING
        result = self.turntable.rotate_to(target)
        self._honour_estop()  # the driver aborts on the forwarded request
        if not result.ok or result.settled is None:
            self._fault("turntable_" + (result.reason_code or "move_failed"))
        self.state = RigState.IDLE
        settled = result.settled
        assert settled is not None
        outcome = StepResult(
            "platter",
            {"platter_deg": target},
            {"platter_deg": settled.measured_angle_deg},
            settled.sample_count,
            result.elapsed_s,
        )
        self._record("move", unit="platter", target=target, reported=settled.measured_angle_deg)
        return outcome

    def _move_arm(self, step: MotionStep) -> StepResult:
        targets: dict[str, float] = {}
        for key, value in step.target.items():
            if key not in _ARM_AXES or not math.isfinite(value):
                raise RigError("arm_target_invalid", key)
            targets[_ARM_AXES[key]] = float(value)
        self.state = RigState.MOVING
        start = self.arm.now()
        try:
            self.arm.send_to(targets)
        except RigError as error:
            self._fault(error.code)
        good = still_off = 0
        while True:
            self._honour_estop()
            if self.arm.now() - start > self.move_timeout_s:
                self._fault("settle_timeout")
            self.arm.sleep(self.poll_s)
            reading = self._read_arm()
            errors = []
            for axis, wanted in targets.items():
                got = reading.pose.get(axis)
                errors.append(math.inf if got is None else abs(got - wanted))
            within = max(errors) <= self.tolerance_deg
            past_grace = self.arm.now() - start >= self.start_grace_s
            if not reading.moving and within:
                good, still_off = good + 1, 0
            elif not reading.moving and past_grace:
                good, still_off = 0, still_off + 1
            else:
                good = still_off = 0
            if still_off >= self.settle_samples:
                self._fault("position_error")
            if good >= self.settle_samples:
                break
        self.state = RigState.IDLE
        reported = {axis: float(reading.pose[axis]) for axis in targets}  # type: ignore[arg-type]
        self._record("move", unit=step.unit, target=dict(targets), reported=reported)
        return StepResult(step.unit, targets, reported, good, self.arm.now() - start)

    # -- stopping and faults ---------------------------------------------------------
    def stop(self) -> None:
        """Ordinary stop of both units; does not raise (usable in ``finally``)."""
        try:
            self.arm.stop()
        except Exception:  # noqa: BLE001 - a stop must reach every unit
            pass
        try:
            if self.turntable.state.value in {"MOVING", "HOMING", "SETTLING"}:
                self.turntable.stop(timeout_s=self.turntable_stop_timeout_s)
        except Exception:  # noqa: BLE001
            pass
        self._record("stop", ok=True)

    def request_emergency_stop(self) -> None:
        """The only call allowed from another thread.

        The turntable driver checks the request between its transport polls; the arm loop checks
        it before every poll and before any step starts.
        """
        self._estop_request.set()
        self.turntable.request_emergency_stop()

    def emergency_stop(self) -> None:
        self.state, self.homed = RigState.ESTOP_LATCHED, False  # latch first, then stop
        self._record("emergency_stop", ok=True)
        self.stop()
        try:
            if self.turntable.state.value != "ESTOP_LATCHED":
                self.turntable.emergency_stop(timeout_s=self.turntable_stop_timeout_s)
        except Exception:  # noqa: BLE001
            pass
        self._estop_request.clear()

    def acknowledge(self, operator_id: str) -> str:
        if self.state not in {RigState.FAULT, RigState.ESTOP_LATCHED}:
            raise RigError("nothing_to_acknowledge")
        if not isinstance(operator_id, str) or not _OPERATOR.fullmatch(operator_id):
            raise RigError("operator_id_invalid")
        self._token = secrets.token_hex(16)
        self._record("acknowledge", operator=operator_id)
        return self._token

    def reset(self, token: str) -> None:
        if self._token is None or not secrets.compare_digest(token, self._token):
            raise RigError("acknowledgement_required")
        if self.turntable.state.value in {"FAULT", "ESTOP_LATCHED"}:
            turntable_token = self.turntable.acknowledge("station-reset")
            result = self.turntable.reset_fault(turntable_token)
            if not result.ok:
                raise RigError("turntable_" + (result.reason_code or "reset_failed"))
        self._token, self.fault_code = None, None
        self._estop_request.clear()  # a request answered by this reset must not fire later
        # Must home again; after a disconnect the arm has to be connected first.
        self.state = RigState.IDLE if self._linked else RigState.DISCONNECTED
        self.homed = False
        self._record("reset", ok=True)

    def _honour_estop(self) -> None:
        if self._estop_request.is_set():
            self.emergency_stop()
            raise RigError("emergency_stop")

    @contextmanager
    def _guard(self) -> Iterator[None]:
        """Any unexpected exception during a command stops the units and latches FAULT."""
        try:
            yield
        except RigError:
            raise
        except Exception as error:  # noqa: BLE001
            self._fault("unexpected_" + type(error).__name__, error)

    def latch_fault(self, code: str) -> None:
        """Stop every unit and latch FAULT (acknowledge + reset + home before any motion).

        For callers that find the rig unsafe outside a command, e.g. a recover whose arm
        position cannot be read or whose jib swing is refused.
        """
        self.stop()
        self.state, self.homed, self.fault_code = RigState.FAULT, False, code
        self._record("fault", code=code)

    def _fault(self, code: str, cause: BaseException | None = None) -> NoReturn:
        self.latch_fault(code)
        raise RigError(code) from cause

    def _read_arm(self) -> ArmReading:
        try:
            reading = self.arm.read()
        except RigError as error:
            self._fault(error.code)
        self._check_layout(reading)
        return reading

    def _check_layout(self, reading: ArmReading) -> None:
        layout = (reading.layout or "").lower()
        if layout != self.arm.expected_layout.lower() or reading.modules_responding is False:
            if self.state in {RigState.IDLE, RigState.MOVING}:
                self._fault("layout_lost")
            raise RigError("layout_refused", reading.layout or "none")

    def _require_idle(self, *, require_homed: bool) -> None:
        if self.state is not RigState.IDLE:
            raise RigError("motion_refused", self.state.value)
        if require_homed and not self.homed:
            raise RigError("not_homed")

    def _record(self, event: str, **detail: object) -> None:
        self.log.append({"event": event, "state": self.state.value, **detail})


# -- simulation ----------------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class SimulatedArmFaults:
    """1-based arm move numbers at which a fault happens."""

    layout_lost_on_move: int | None = None
    stall_on_move: int | None = None  # stops halfway and reports idle
    stuck_moving_on_move: int | None = None  # never reports idle
    disconnect_on_move: int | None = None
    low_battery_from_move: int | None = None  # battery reads 10 % from this move on
    busy_on_connect: bool = False  # another program (the edelkrone app) holds the unit


class SimulatedArm:
    """Jib + head layout on a virtual clock; axes start one after another (as the SDK warns)."""

    expected_layout = "pan_tilt_and_jib_plus"

    def __init__(
        self,
        *,
        seed: int,
        speed_deg_s: float = 20.0,
        jitter_deg: float = 0.01,
        faults: SimulatedArmFaults = SimulatedArmFaults(),
        start_pose: Mapping[str, float] | None = None,
    ) -> None:
        self._rng = random.Random(seed)
        self._speed, self._jitter, self._faults = speed_deg_s, jitter_deg, faults
        self._now = 0.0
        self._pose = dict(
            start_pose or {"pan_deg": 0.0, "tilt_deg": 0.0, "jib_pan_deg": 0.0, "jib_tilt_deg": 0.0}
        )
        self._queue: list[tuple[str, float, float]] = []  # axis, start time, target
        self._moves = 0
        self._connected = False
        self._layout_ok = True
        self._stuck = False
        self.commands: list[dict[str, float]] = []

    def connect(self, timeout_s: float) -> None:
        if self._faults.busy_on_connect:
            raise RigError("sdk_already_connected", "held by another program")
        self._connected = True
        self._layout_ok = True  # connecting with the module addresses forms the layout again

    def disconnect(self) -> None:
        self._connected = False

    def now(self) -> float:
        return self._now

    def sleep(self, seconds: float) -> None:
        self._now += seconds
        self._advance()

    def send_to(self, targets: Mapping[str, float]) -> None:
        self._require_link()
        self._moves += 1
        self.commands.append(dict(targets))
        f = self._faults
        if f.layout_lost_on_move == self._moves:
            self._layout_ok = False
        if f.disconnect_on_move == self._moves:
            self._connected = False
        self._stuck = f.stuck_moving_on_move == self._moves
        stall = f.stall_on_move == self._moves
        start = self._now
        for index, (axis, target) in enumerate(targets.items()):
            if stall:
                target = (self._pose[axis] + target) / 2.0
            self._queue.append((axis, start + 0.1 * index, target))  # not in step

    def read(self) -> ArmReading:
        self._require_link()
        pose = {k: v + self._rng.gauss(0.0, self._jitter) for k, v in self._pose.items()}
        moving = bool(self._queue) or self._stuck
        low = self._faults.low_battery_from_move
        return ArmReading(
            moving,
            pose,
            self.expected_layout if self._layout_ok else "none",
            self._layout_ok,
            10.0 if low is not None and self._moves + 1 >= low else 80.0,
        )

    def stop(self) -> None:
        self._queue.clear()
        self._stuck = False

    def _advance(self) -> None:
        remaining = []
        for axis, begin, target in self._queue:
            if self._now <= begin:
                remaining.append((axis, begin, target))
                continue
            travel = self._speed * (self._now - begin)
            current = self._pose[axis]
            if abs(target - current) <= travel:
                self._pose[axis] = target
            else:
                self._pose[axis] = current + math.copysign(travel, target - current)
                remaining.append((axis, self._now, target))
        self._queue = remaining

    def _require_link(self) -> None:
        if not self._connected:
            raise RigError("not_connected")


__all__ = [
    "CAPTURE_STATION_FLAG_ENV",
    "LIMITATIONS",
    "RIG_BACKEND_CONTRACT",
    "ArmReading",
    "ArmUnit",
    "RigError",
    "RigState",
    "SimulatedArm",
    "SimulatedArmFaults",
    "StationRig",
    "StepResult",
    "capture_station_enabled",
]
