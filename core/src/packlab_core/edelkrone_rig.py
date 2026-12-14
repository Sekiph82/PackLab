"""PL-0527: edelkrone adapter for the capture station (untested on a real device).

The edelkrone Python SDK (``edelkrone``, MIT, BLE through ``bleak``) is an OPTIONAL,
owner-installed dependency: it is not in ``uv.lock`` or the Studio build, and it is imported
only inside ``connect_edelkrone_station`` when ``PACKLAB_CAPTURE_STATION_ENABLED=true``.
Importing this module never imports the SDK.

* ``EdelkroneArm``: the jib + pan/tilt head layout as one ``ArmUnit``. The layout is formed
  explicitly (``with_modules``) and checked on connect and on every reading; a dissolved or
  different layout is a fault, never silently accepted.
* ``EdelkroneTurntableTransport``: a HeadONE turning the Turntable Module, adapted to the
  PL-0425 frame protocol (HOME/MOVE/STOP/ESTOP) so ``TurntableDriver`` keeps its state
  machine, settle rule and clockwise anti-backlash approach. HOME drives to pan 0 of the
  unit's own reference; the sign that makes pan positive clockwise seen from above is set by
  ``pan_sign`` and must be checked on the real rig (PL-0533).

Facts relied on are from the SDK 0.1.5 user guide: ``move.to`` axis names, ``wait`` via
``status.activity``, ``stop(settle=...)`` latency (about 0.6-1.3 s in a layout), no automatic
reconnect, a layout dissolving after about 5 s of module silence, V4 jibs not supported under
a head in release 0.1.
"""

from __future__ import annotations

import importlib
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

EDELKRONE_ARM_LAYOUT = "pan_tilt_and_jib_plus"
_ARM_AXES = ("pan_deg", "tilt_deg", "jib_pan_deg", "jib_tilt_deg")


def _name(value: object) -> str:
    """Enum member (EdlSetup, RigAxis) or text -> lower-case name; None -> ""."""
    if value is None:
        return ""
    return str(getattr(value, "name", value)).strip().lower()


def _sdk_code(error: BaseException) -> str:
    reason = getattr(error, "reason", None)
    return f"sdk_{reason}" if isinstance(reason, str) and reason else "sdk_error"


class EdelkroneArm:
    """Jib + head layout driven through the head's ``Device``."""

    expected_layout = EDELKRONE_ARM_LAYOUT

    def __init__(
        self,
        sdk: ModuleType | Any,
        *,
        head_mac: str,
        module_macs: Sequence[str],
        clock: Callable[[], float] = time.monotonic,
        sleeper: Callable[[float], None] = time.sleep,
    ) -> None:
        self._sdk, self._head_mac, self._modules = sdk, head_mac, list(module_macs)
        self._clock, self._sleep = clock, sleeper
        self._device: Any = None

    def connect(self, timeout_s: float) -> None:
        try:
            self._device = self._sdk.connect(
                mac=self._head_mac, with_modules=self._modules or None, timeout=timeout_s
            )
        except self._sdk.Error as error:
            raise RigError(_sdk_code(error), getattr(error, "message", "")) from error
        info = self._device.info
        layout = _name(getattr(info, "layout", None))
        axes = {_name(axis) for axis in getattr(info, "axes", ())}
        if layout != self.expected_layout:
            raise RigError("layout_refused", layout or "none")
        if not {"pan", "tilt", "jib_pan", "jib_tilt"} <= axes:
            raise RigError("layout_refused", "missing axes")

    def disconnect(self) -> None:
        if self._device is not None:
            try:
                self._device.disconnect()
            finally:
                self._device = None

    def send_to(self, targets: Mapping[str, float]) -> None:
        unknown = set(targets) - set(_ARM_AXES)
        if unknown:
            raise RigError("arm_target_invalid", ",".join(sorted(unknown)))
        device = self._require()
        try:
            device.move.to(**{axis: float(value) for axis, value in targets.items()})
        except self._sdk.Error as error:
            raise RigError(_sdk_code(error), getattr(error, "message", "")) from error

    def read(self) -> ArmReading:
        device = self._require()
        try:
            device.refresh()
        except self._sdk.Error as error:
            raise RigError(_sdk_code(error), getattr(error, "message", "")) from error
        status = device.status
        if not getattr(status, "position_is_trusted", False):
            raise RigError("position_not_trusted")
        pose = status.pose
        return ArmReading(
            moving=device.move.is_moving is not False,  # None: no reading yet
            pose={axis: getattr(pose, axis, None) for axis in _ARM_AXES},
            layout=_name(status.layout) or None,
            modules_responding=status.modules_responding,
        )

    def stop(self) -> None:
        if self._device is not None:
            self._device.move.stop(settle=0)  # the SDK's stop() never raises

    def now(self) -> float:
        return self._clock()

    def sleep(self, seconds: float) -> None:
        self._sleep(seconds)

    def _require(self) -> Any:
        if self._device is None:
            raise RigError("not_connected")
        return self._device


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
        self._sdk, self._mac, self._sign, self._poll = sdk, headone_mac, pan_sign, poll_s
        self._clock, self._sleep = clock, sleeper
        self._device: Any = None
        self._inbox: deque[Message] = deque()
        self._seq = 0

    def open(self, timeout_s: float) -> None:
        try:
            self._device = self._sdk.connect(mac=self._mac, timeout=max(timeout_s, 1.0))
        except self._sdk.Error as error:
            raise TurntableTransportDisconnected(_sdk_code(error)) from error
        axes = {_name(axis) for axis in getattr(self._device.info, "axes", ())}
        if "pan" not in axes:
            self.close()
            raise TurntableTransportDisconnected("turntable_unit_has_no_pan_axis")

    def close(self) -> None:
        if self._device is not None:
            try:
                self._device.disconnect()
            finally:
                self._device = None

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
    """Connect arm layout and turntable; the rig still has to be homed before any move."""
    module = sdk if sdk is not None else load_edelkrone_sdk(env)
    if sdk is not None and not capture_station_enabled(env):
        raise RigError("capture_station_disabled")
    arm = EdelkroneArm(module, head_mac=head_mac, module_macs=[jib_mac])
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
]
