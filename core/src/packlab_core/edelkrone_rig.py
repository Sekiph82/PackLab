"""PL-0527: edelkrone adapter for the capture station (untested on a real device).

The edelkrone Python SDK (``edelkrone``, MIT, BLE through ``bleak``) is an OPTIONAL,
owner-installed dependency: it is not in ``uv.lock`` or the Studio build, and it is imported
only inside ``connect_edelkrone_station`` when ``PACKLAB_CAPTURE_STATION_ENABLED=true``.
Importing this module never imports the SDK.

* ``EdelkroneArm``: the jib and the pan/tilt head as one ``ArmUnit`` over TWO separate SDK
  connections. The vendor confirmed (2026-12) that SDK release 0.1 does not drive a
  fourth-generation jib (JibPLUS v2) paired under a head as one set; each unit is connected
  on its own and the station sequences them (stop, then shoot), so the units are not
  motion-synchronised. Each unit is checked on connect for the axes it must have.
* ``EdelkroneTurntableTransport``: a HeadONE v2 turning the Turntable Module (rated by the
  vendor for 9 kg with a HeadONE v2; keep heavy products centred), adapted to the PL-0425
  frame protocol (HOME/MOVE/STOP/ESTOP) so ``TurntableDriver`` keeps its state machine,
  settle rule and clockwise anti-backlash approach. HOME drives to pan 0 of the unit's own
  reference; the sign that makes pan positive clockwise seen from above is set by
  ``pan_sign`` and must be checked on the real rig (PL-0533).

Target SDK: 0.1.6 (downloaded with the owner's approval and read as source; not installed). In
0.1.6 ``connect()`` returns after a first reading, and the BLE address is matched
case-insensitively. Facts relied on
(SDK user guide and the vendor's written answers): one ``edelkrone.connect(mac=...)`` per unit,
the BLE address chosen explicitly because several units of one model can be in range;
``move.to`` axis names (head ``pan_deg``/``tilt_deg``, jib ``jib_pan_deg``/``jib_tilt_deg``,
HeadONE ``pan_deg``); ``status.activity`` / ``move.is_moving``; ``stop(settle=...)`` never
raises, also when disconnected; no automatic reconnect. A move to a pose or angle CONTINUES TO
COMPLETION after the BLE link is lost, so every unit gets ``move.stop()`` before it is
disconnected, and on connect a unit still moving (from an earlier, lost session) is stopped
first. The units also have a physical stop button; the primary E-stop stays the power cut.
"""

from __future__ import annotations

import importlib
import math
import time
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from types import ModuleType
from typing import Any

from packlab_core.rig_backend import ArmReading, RigError, StationRig, capture_station_enabled
from packlab_core.turntable_driver import (
    Ack,
    CommandFrame,
    Message,
    StatusReport,
    TurntableDriver,
    TurntableTransportDisconnected,
)

EDELKRONE_ARM_LAYOUT = "head_plus_and_jib_plus_separate"
_HEAD_AXES = ("pan_deg", "tilt_deg")
_JIB_AXES = ("jib_pan_deg", "jib_tilt_deg")
_ARM_AXES = _HEAD_AXES + _JIB_AXES


def _name(value: object) -> str:
    """Enum member (EdlSetup, RigAxis) or text -> lower-case name; None -> ""."""
    if value is None:
        return ""
    return str(getattr(value, "name", value)).strip().lower()


def _sdk_code(error: BaseException) -> str:
    reason = getattr(error, "reason", None)
    return f"sdk_{reason}" if isinstance(reason, str) and reason else "sdk_error"


def _stop_quietly(device: Any) -> None:
    """``move.stop`` is documented never to raise; guard anyway so cleanup always runs."""
    try:
        device.move.stop(settle=0)
    except Exception:  # noqa: BLE001 - cleanup must not mask the original error
        pass


STOP_ON_CONNECT_TIMEOUT_S = 3.0  # SDK stop() takes about 0.6-1.3 s; allow margin


def unit_address(value: str) -> str:
    """A BLE address as one spelling (upper case, trimmed); empty is refused."""
    text = str(value or "").strip().upper()
    if not text:
        raise RigError("unit_address_invalid")
    return text


def _stop_if_still_moving(
    device: Any,
    *,
    clock: Callable[[], float],
    sleeper: Callable[[float], None],
    timeout_s: float = STOP_ON_CONNECT_TIMEOUT_S,
) -> bool:
    """A unit left moving by a lost session keeps going: stop it and wait until it is idle.

    Returns False when the unit cannot be shown idle within ``timeout_s`` (no reading, or still
    moving); the caller refuses the connection rather than home a unit that is still coasting.
    """
    try:
        device.refresh()
    except Exception:  # noqa: BLE001 - no reading: stop it anyway and refuse (PL-0533 checks
        # that the real SDK gives a reading on the first refresh)
        _stop_quietly(device)
        return False
    if device.move.is_moving is False:
        return True
    _stop_quietly(device)
    deadline = clock() + timeout_s
    while clock() < deadline:
        sleeper(0.1)
        try:
            device.refresh()
        except Exception:  # noqa: BLE001
            return False
        if device.move.is_moving is False:
            return True
    return False


def _release_keeping_cause(devices: Sequence[Any]) -> None:
    """Cleanup after a failed connect: release, but let the original error explain the failure."""
    try:
        _release(devices)
    except BaseException:  # noqa: BLE001, S110 - the links are closed; the first error matters
        pass


def _release(devices: Sequence[Any]) -> None:
    """Stop EVERY unit first, then close every link; re-raise the first close error.

    A move continues to completion after a lost link, so no failure while closing one unit may
    keep another from being stopped or from being closed.
    """
    for device in devices:
        _stop_quietly(device)
    first: BaseException | None = None
    for device in devices:
        try:
            device.disconnect()
        except BaseException as error:  # noqa: BLE001 - every link is closed before raising
            first = first or error
    if first is not None:
        raise first


class EdelkroneArm:
    """Pan/tilt head and jib, each on its own SDK connection, seen as one ``ArmUnit``."""

    expected_layout = EDELKRONE_ARM_LAYOUT

    def __init__(
        self,
        sdk: ModuleType | Any,
        *,
        head_mac: str,
        jib_mac: str,
        clock: Callable[[], float] = time.monotonic,
        sleeper: Callable[[float], None] = time.sleep,
    ) -> None:
        head_mac, jib_mac = unit_address(head_mac), unit_address(jib_mac)
        if head_mac == jib_mac:
            raise RigError("unit_address_invalid")
        self._sdk, self._head_mac, self._jib_mac = sdk, head_mac, jib_mac
        self._clock, self._sleep = clock, sleeper
        self._head: Any = None
        self._jib: Any = None

    def connect(self, timeout_s: float) -> None:
        try:
            self._head = self._open(self._head_mac, {"pan", "tilt"}, timeout_s)
            self._jib = self._open(self._jib_mac, {"jib_pan", "jib_tilt"}, timeout_s)
        except BaseException:
            devices = [d for d in (self._jib, self._head) if d is not None]
            self._jib = self._head = None
            _release_keeping_cause(devices)
            raise

    def _open(self, mac: str, needed: set[str], timeout_s: float) -> Any:
        try:
            device = self._sdk.connect(mac=mac, timeout=timeout_s)
        except self._sdk.Error as error:
            raise RigError(_sdk_code(error), getattr(error, "message", "")) from error
        try:
            if not _stop_if_still_moving(device, clock=self._clock, sleeper=self._sleep):
                raise RigError("unit_not_idle_on_connect", mac)
            axes = {_name(axis) for axis in getattr(device.info, "axes", ())}
            if not needed <= axes:
                raise RigError("layout_refused", f"{mac}: missing axes")
        except BaseException:
            _release_keeping_cause([device])  # never leave a link open, or a unit unstopped
            raise
        return device

    def disconnect(self) -> None:
        devices = [d for d in (self._jib, self._head) if d is not None]
        self._jib = self._head = None
        _release(devices)  # all stopped first; every link closed even if one close fails

    def send_to(self, targets: Mapping[str, float]) -> None:
        unknown = set(targets) - set(_ARM_AXES)
        if unknown:
            raise RigError("arm_target_invalid", ",".join(sorted(unknown)))
        head, jib = self._require()
        for device, axes in ((jib, _JIB_AXES), (head, _HEAD_AXES)):
            part = {axis: float(targets[axis]) for axis in axes if axis in targets}
            if not part:
                continue
            try:
                device.move.to(**part)
            except self._sdk.Error as error:
                raise RigError(_sdk_code(error), getattr(error, "message", "")) from error

    def read(self) -> ArmReading:
        head, jib = self._require()
        pose: dict[str, float | None] = {}
        moving = False
        batteries: list[float] = []
        for device, axes in ((head, _HEAD_AXES), (jib, _JIB_AXES)):
            try:
                device.refresh()
            except self._sdk.Error as error:
                raise RigError(_sdk_code(error), getattr(error, "message", "")) from error
            status = device.status
            if not getattr(status, "position_is_trusted", False):
                raise RigError("position_not_trusted")
            pose.update({axis: getattr(status.pose, axis, None) for axis in axes})
            level = getattr(status, "battery_percent", None)  # SDK 0.1.6 status field
            if isinstance(level, (int, float)) and not isinstance(level, bool):
                batteries.append(float(level))
            moving = moving or device.move.is_moving is not False  # None: no reading yet
        return ArmReading(
            moving=moving,
            pose=pose,
            layout=EDELKRONE_ARM_LAYOUT,
            modules_responding=True,
            # lowest unit; a NaN (min() would skip it by order) stays NaN and is refused
            battery_percent=(
                (math.nan if any(math.isnan(b) for b in batteries) else min(batteries))
                if batteries
                else None
            ),
        )

    def stop(self) -> None:
        for device in (self._head, self._jib):
            if device is not None:
                _stop_quietly(device)

    def now(self) -> float:
        return self._clock()

    def sleep(self, seconds: float) -> None:
        self._sleep(seconds)

    def _require(self) -> tuple[Any, Any]:
        if self._head is None or self._jib is None:
            raise RigError("not_connected")
        return self._head, self._jib


class EdelkroneTurntableTransport:
    """HeadONE + Turntable Module behind the PL-0425 ``TurntableTransport`` protocol."""

    def __init__(
        self,
        sdk: ModuleType | Any,
        *,
        headone_mac: str,
        pan_sign: float = 1.0,
        poll_s: float = 0.05,
        clock: Callable[[], float] = time.monotonic,
        sleeper: Callable[[float], None] = time.sleep,
    ) -> None:
        if pan_sign not in (1.0, -1.0):
            raise RigError("pan_sign_invalid")
        self._sdk, self._sign, self._poll = sdk, pan_sign, poll_s
        self._mac = unit_address(headone_mac)
        self._clock, self._sleep = clock, sleeper
        self._device: Any = None
        self._inbox: deque[Message] = deque()
        self._seq = 0

    def open(self, timeout_s: float) -> None:
        try:
            self._device = self._sdk.connect(mac=self._mac, timeout=max(timeout_s, 1.0))
        except self._sdk.Error as error:
            raise TurntableTransportDisconnected(_sdk_code(error)) from error
        try:
            if not _stop_if_still_moving(self._device, clock=self._clock, sleeper=self._sleep):
                raise TurntableTransportDisconnected("unit_not_idle_on_connect")
            axes = {_name(axis) for axis in getattr(self._device.info, "axes", ())}
            if "pan" not in axes:
                raise TurntableTransportDisconnected("turntable_unit_has_no_pan_axis")
        except BaseException:
            device, self._device = self._device, None
            _release_keeping_cause([device])
            raise

    def close(self) -> None:
        device, self._device = self._device, None
        if device is not None:
            _release([device])  # a platter move would otherwise finish on its own

    def send(self, frame: CommandFrame) -> None:
        device = self._require()
        try:
            if frame.verb == "HOME":
                device.move.to(pan_deg=0.0)
            elif frame.verb == "MOVE":
                assert frame.target_deg is not None
                device.move.to(pan_deg=self._sign * float(frame.target_deg))
            else:  # STOP and ESTOP: the SDK has one stop; it never raises
                device.move.stop(settle=0)
            accepted = True
        except self._sdk.Error as error:
            if getattr(error, "reason", None) in {"not_connected", "dropped"}:
                raise TurntableTransportDisconnected(_sdk_code(error)) from error
            accepted = False
        self._inbox.append(Ack(frame.command_id, accepted))

    def receive(self, timeout_s: float) -> Message | None:
        if self._inbox:
            return self._inbox.popleft()
        device = self._require()
        self._sleep(min(self._poll, max(timeout_s, 0.0)))
        try:
            device.refresh()
        except self._sdk.Error as error:
            raise TurntableTransportDisconnected(_sdk_code(error)) from error
        status = device.status
        pan = getattr(status.pose, "pan_deg", None)
        if pan is None or not getattr(status, "position_is_trusted", False):
            return None
        self._seq += 1
        return StatusReport(
            self._seq, (self._sign * float(pan)) % 360.0, device.move.is_moving is not False
        )

    def now(self) -> float:
        return self._clock()

    def _require(self) -> Any:
        if self._device is None:
            raise TurntableTransportDisconnected("not_connected")
        return self._device


def load_edelkrone_sdk(env: Mapping[str, str] | None = None) -> ModuleType:
    """Import the optional SDK only when the capture station flag is on."""
    if not capture_station_enabled(env):
        raise RigError("capture_station_disabled")
    try:
        return importlib.import_module("edelkrone")
    except ModuleNotFoundError as error:
        raise RigError("edelkrone_sdk_not_installed") from error


def connect_edelkrone_station(
    *,
    head_mac: str,
    jib_mac: str,
    headone_mac: str,
    pan_sign: float = 1.0,
    sdk: ModuleType | Any | None = None,
    env: Mapping[str, str] | None = None,
    timeout_s: float = 30.0,
) -> StationRig:
    """Connect head, jib and turntable separately; the rig still has to be homed before any move."""
    module = sdk if sdk is not None else load_edelkrone_sdk(env)
    if sdk is not None and not capture_station_enabled(env):
        raise RigError("capture_station_disabled")
    if len({unit_address(head_mac), unit_address(jib_mac), unit_address(headone_mac)}) != 3:
        raise RigError("unit_address_invalid")  # one BLE address per unit
    arm = EdelkroneArm(module, head_mac=head_mac, jib_mac=jib_mac)
    transport = EdelkroneTurntableTransport(module, headone_mac=headone_mac, pan_sign=pan_sign)
    rig = StationRig(arm, TurntableDriver(transport))
    rig.connect(timeout_s)
    return rig


__all__ = [
    "EDELKRONE_ARM_LAYOUT",
    "EdelkroneArm",
    "EdelkroneTurntableTransport",
    "connect_edelkrone_station",
    "load_edelkrone_sdk",
    "unit_address",
]
