"""PL-0527: edelkrone adapter against a FAKE SDK module (no real device, no BLE).

The fake mimics only what the SDK 0.1.5 user guide documents and the adapter uses: connect()
by address with with_modules, info.layout / info.axes as enum members, status (pose,
layout, modules_responding, position_is_trusted), move.to / move.stop / move.is_moving,
refresh(), disconnect() and Error subclasses with a ``reason``.
"""

from __future__ import annotations

import enum
import os
import subprocess
import sys
from types import SimpleNamespace

import pytest
from test_rig_kinematics import BOTTLE_3L, SYNTHETIC

from packlab_core.edelkrone_rig import (
    EdelkroneArm,
    EdelkroneTurntableTransport,
    connect_edelkrone_station,
    load_edelkrone_sdk,
)
from packlab_core.rig_backend import RigError, RigState
from packlab_core.rig_kinematics import plan_station_run
from packlab_core.station_recipe import owner_recipe
from packlab_core.turntable_driver import CommandFrame, StatusReport

ON = {"PACKLAB_CAPTURE_STATION_ENABLED": "true"}
HEAD, JIB, HEADONE = "A4:C1:38:00:00:01", "A4:C1:38:00:00:02", "A4:C1:38:00:00:03"


class EdlSetup(enum.Enum):
    PAN_TILT_AND_JIB_PLUS = 1
    PAN_TILT_AND_SLIDE = 2
    PAN_ONLY = 3


class RigAxis(enum.Enum):
    PAN = 1
    TILT = 2
    JIB_PAN = 3
    JIB_TILT = 4


class FakeError(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason, self.message = reason, reason


class FakeMove:
    def __init__(self, device: FakeDevice) -> None:
        self._device = device
        self.is_moving = False
        self.calls: list[dict[str, float]] = []

    def to(self, **axes: float) -> None:
        self.calls.append(axes)
        for axis, value in axes.items():
            setattr(self._device.status.pose, axis, value)  # arrives at once

    def stop(self, settle: float = 2.0) -> None:
        self.calls.append({"stop": settle})


class FakeDevice:
    def __init__(self, layout: EdlSetup, axes: tuple[RigAxis, ...]) -> None:
        self.info = SimpleNamespace(layout=layout, axes=axes)
        self.status = SimpleNamespace(
            pose=SimpleNamespace(pan_deg=0.0, tilt_deg=0.0, jib_pan_deg=None, jib_tilt_deg=None),
            layout=layout,
            modules_responding=True,
            position_is_trusted=True,
        )
        if RigAxis.JIB_TILT in axes:
            self.status.pose.jib_pan_deg = self.status.pose.jib_tilt_deg = 0.0
        self.move = FakeMove(self)
        self.connected = True

    def refresh(self) -> None:
        if not self.connected:
            raise FakeError("not_connected")

    def disconnect(self) -> None:
        self.connected = False


class FakeSdk:
    Error = FakeError

    def __init__(self, head_layout: EdlSetup = EdlSetup.PAN_TILT_AND_JIB_PLUS) -> None:
        self.head_layout = head_layout
        self.devices: dict[str, FakeDevice] = {}
        self.connect_calls: list[dict[str, object]] = []

    def connect(self, *, mac: str, with_modules=None, timeout: float = 20.0) -> FakeDevice:
        self.connect_calls.append({"mac": mac, "with_modules": with_modules})
        if mac == HEAD:
            axes = (RigAxis.PAN, RigAxis.TILT, RigAxis.JIB_PAN, RigAxis.JIB_TILT)
            device = FakeDevice(self.head_layout, axes)
        elif mac == HEADONE:
            device = FakeDevice(EdlSetup.PAN_ONLY, (RigAxis.PAN,))
        else:
            raise FakeError("not_found")
        self.devices[mac] = device
        return device


def _no_sleep(_seconds: float) -> None:
    return None


def test_importing_the_adapter_does_not_import_the_sdk() -> None:
    code = "import sys, packlab_core.edelkrone_rig; print('edelkrone' in sys.modules)"
    out = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        check=True,
        env={**os.environ, "PYTHONPATH": os.pathsep.join(p for p in sys.path if p)},
    )
    assert out.stdout.strip() == "False"


def test_sdk_is_loaded_only_with_the_flag_on(monkeypatch) -> None:
    with pytest.raises(RigError, match="capture_station_disabled"):
        load_edelkrone_sdk({})
    monkeypatch.setitem(sys.modules, "edelkrone", None)  # not installed
    with pytest.raises(RigError, match="edelkrone_sdk_not_installed"):
        load_edelkrone_sdk(ON)
    with pytest.raises(RigError, match="capture_station_disabled"):
        connect_edelkrone_station(head_mac=HEAD, jib_mac=JIB, headone_mac=HEADONE, sdk=FakeSdk())


def test_station_connects_layout_with_modules_and_runs_the_plan() -> None:
    sdk = FakeSdk()
    rig = connect_edelkrone_station(
        head_mac=HEAD, jib_mac=JIB, headone_mac=HEADONE, sdk=sdk, env=ON
    )
    assert sdk.connect_calls[0] == {"mac": HEAD, "with_modules": [JIB]}
    rig.arm._sleep = _no_sleep  # type: ignore[attr-defined]  # noqa: SLF001
    rig.turntable._t._sleep = _no_sleep  # type: ignore[attr-defined]  # noqa: SLF001
    rig.home()
    plan = plan_station_run(owner_recipe(), SYNTHETIC, BOTTLE_3L)
    for step in plan.steps[:40]:  # park -> ring 1 and two dozen platter stops
        rig.execute(step)
    head_moves = sdk.devices[HEAD].move.calls
    assert {"tilt_deg": -10.0, "pan_deg": 0.0} in head_moves
    assert any("jib_tilt_deg" in call for call in head_moves)
    assert rig.state is RigState.IDLE


def test_wrong_or_dissolved_layout_is_a_fault_not_accepted() -> None:
    with pytest.raises(RigError, match="layout_refused"):
        connect_edelkrone_station(
            head_mac=HEAD,
            jib_mac=JIB,
            headone_mac=HEADONE,
            sdk=FakeSdk(EdlSetup.PAN_TILT_AND_SLIDE),
            env=ON,
        )
    sdk = FakeSdk()
    rig = connect_edelkrone_station(
        head_mac=HEAD, jib_mac=JIB, headone_mac=HEADONE, sdk=sdk, env=ON
    )
    rig.arm._sleep = _no_sleep  # type: ignore[attr-defined]  # noqa: SLF001
    rig.turntable._t._sleep = _no_sleep  # type: ignore[attr-defined]  # noqa: SLF001
    rig.home()
    sdk.devices[HEAD].status.layout = None  # the jib went silent: layout dissolved
    plan = plan_station_run(owner_recipe(), SYNTHETIC, BOTTLE_3L)
    with pytest.raises(RigError, match="layout_lost"):
        rig.execute(plan.steps[0])
    assert rig.state is RigState.FAULT


def test_sdk_errors_and_untrusted_positions_map_to_codes() -> None:
    sdk = FakeSdk()
    arm = EdelkroneArm(sdk, head_mac="00:00:00:00:00:09", module_macs=[JIB])
    with pytest.raises(RigError, match="sdk_not_found"):
        arm.connect(1.0)
    arm = EdelkroneArm(sdk, head_mac=HEAD, module_macs=[JIB])
    with pytest.raises(RigError, match="not_connected"):
        arm.read()
    arm.connect(1.0)
    sdk.devices[HEAD].status.position_is_trusted = False
    with pytest.raises(RigError, match="position_not_trusted"):
        arm.read()
    with pytest.raises(RigError, match="arm_target_invalid"):
        arm.send_to({"slide_cm": 3.0})


def test_turntable_transport_maps_frames_and_pan_sign() -> None:
    sdk = FakeSdk()
    transport = EdelkroneTurntableTransport(
        sdk, headone_mac=HEADONE, pan_sign=-1.0, sleeper=_no_sleep
    )
    transport.open(1.0)
    transport.send(CommandFrame(1, "MOVE", 30.0))
    assert transport.receive(0.1).accepted is True  # type: ignore[union-attr]
    assert sdk.devices[HEADONE].move.calls[-1] == {"pan_deg": -30.0}
    report = transport.receive(0.1)
    assert isinstance(report, StatusReport) and report.position_deg == pytest.approx(30.0)
    transport.send(CommandFrame(2, "ESTOP"))
    assert sdk.devices[HEADONE].move.calls[-1] == {"stop": 0}
    with pytest.raises(RigError, match="pan_sign_invalid"):
        EdelkroneTurntableTransport(sdk, headone_mac=HEADONE, pan_sign=2.0)


def test_unknown_motion_state_counts_as_moving_and_headone_needs_pan() -> None:
    sdk = FakeSdk()
    arm = EdelkroneArm(sdk, head_mac=HEAD, module_macs=[JIB])
    arm.connect(1.0)
    sdk.devices[HEAD].move.is_moving = None  # no reading yet
    assert arm.read().moving is True

    class NoPanSdk(FakeSdk):
        def connect(self, *, mac, with_modules=None, timeout=20.0):
            device = FakeDevice(EdlSetup.PAN_TILT_AND_SLIDE, (RigAxis.TILT,))
            self.devices[mac] = device
            return device

    transport = EdelkroneTurntableTransport(NoPanSdk(), headone_mac=HEADONE)
    with pytest.raises(Exception, match="turntable_unit_has_no_pan_axis"):
        transport.open(1.0)
