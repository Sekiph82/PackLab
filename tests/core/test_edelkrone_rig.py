"""PL-0527: edelkrone adapter against a FAKE SDK module (no real device, no BLE).

The fake mimics only what the SDK user guide and the vendor's written answers document and the
adapter uses: one connect() per unit by BLE address (no jib-under-head set in release 0.1),
info.axes as enum members, status (pose, position_is_trusted), move.to / move.stop /
move.is_moving, refresh(), disconnect() and Error subclasses with a ``reason``.
"""

from __future__ import annotations

import enum
import math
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
    JIB_PLUS = 4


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
        self.stuck = False  # True: stop() does not halt the unit
        self.calls: list[dict[str, float]] = []

    def to(self, **axes: float) -> None:
        self.calls.append(axes)
        for axis, value in axes.items():
            setattr(self._device.status.pose, axis, value)  # arrives at once

    def stop(self, settle: float = 2.0) -> None:
        self.calls.append({"stop": settle})
        if not self.stuck:
            self.is_moving = False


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
        if RigAxis.PAN not in axes:
            self.status.pose.pan_deg = self.status.pose.tilt_deg = None
        self.move = FakeMove(self)
        self.connected = True

    def refresh(self) -> None:
        if not self.connected:
            raise FakeError("not_connected")

    def disconnect(self) -> None:
        self.connected = False


class FakeSdk:
    Error = FakeError

    def __init__(self, jib_axes: tuple[RigAxis, ...] = (RigAxis.JIB_PAN, RigAxis.JIB_TILT)) -> None:
        self.jib_axes = jib_axes
        self.devices: dict[str, FakeDevice] = {}
        self.connect_calls: list[str] = []
        self.moving_on_connect: set[str] = set()

    def connect(self, *, mac: str, timeout: float = 20.0) -> FakeDevice:
        self.connect_calls.append(mac)
        if mac == HEAD:
            device = FakeDevice(EdlSetup.PAN_TILT_AND_SLIDE, (RigAxis.PAN, RigAxis.TILT))
        elif mac == JIB:
            device = FakeDevice(EdlSetup.JIB_PLUS, self.jib_axes)
        elif mac == HEADONE:
            device = FakeDevice(EdlSetup.PAN_ONLY, (RigAxis.PAN,))
        else:
            raise FakeError("not_found")
        device.move.is_moving = mac in self.moving_on_connect  # left moving by a lost link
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


def test_station_connects_each_unit_separately_and_runs_the_plan() -> None:
    sdk = FakeSdk()
    rig = connect_edelkrone_station(
        head_mac=HEAD, jib_mac=JIB, headone_mac=HEADONE, sdk=sdk, env=ON
    )
    assert sorted(sdk.connect_calls) == sorted([HEAD, JIB, HEADONE])  # three links, no set
    rig.arm._sleep = _no_sleep  # type: ignore[attr-defined]  # noqa: SLF001
    rig.turntable._t._sleep = _no_sleep  # type: ignore[attr-defined]  # noqa: SLF001
    rig.home()
    plan = plan_station_run(owner_recipe(), SYNTHETIC, BOTTLE_3L)
    for step in plan.steps[:40]:  # park -> ring 1 and two dozen platter stops
        rig.execute(step)
    head_moves = sdk.devices[HEAD].move.calls
    jib_moves = sdk.devices[JIB].move.calls
    assert {"tilt_deg": -10.0, "pan_deg": 0.0} in head_moves
    assert not any("jib_tilt_deg" in call for call in head_moves)  # jib axes go to the jib
    assert any("jib_tilt_deg" in call for call in jib_moves)
    assert not any("pan_deg" in call for call in jib_moves)
    assert rig.state is RigState.IDLE


def test_wrong_unit_or_lost_jib_is_a_fault_not_accepted() -> None:
    wrong = FakeSdk(jib_axes=(RigAxis.PAN,))  # the jib address points at another unit
    with pytest.raises(RigError, match="layout_refused"):
        connect_edelkrone_station(
            head_mac=HEAD, jib_mac=JIB, headone_mac=HEADONE, sdk=wrong, env=ON
        )
    assert wrong.devices[HEAD].connected is False  # the head link is not left open
    with pytest.raises(RigError, match="unit_address_invalid"):
        connect_edelkrone_station(
            head_mac=HEAD, jib_mac=HEAD, headone_mac=HEADONE, sdk=FakeSdk(), env=ON
        )
    sdk = FakeSdk()
    rig = connect_edelkrone_station(
        head_mac=HEAD, jib_mac=JIB, headone_mac=HEADONE, sdk=sdk, env=ON
    )
    rig.arm._sleep = _no_sleep  # type: ignore[attr-defined]  # noqa: SLF001
    rig.turntable._t._sleep = _no_sleep  # type: ignore[attr-defined]  # noqa: SLF001
    rig.home()
    sdk.devices[JIB].connected = False  # the jib link dropped
    plan = plan_station_run(owner_recipe(), SYNTHETIC, BOTTLE_3L)
    with pytest.raises(RigError, match="sdk_not_connected"):
        rig.execute(plan.steps[0])
    assert rig.state is RigState.FAULT
    assert sdk.devices[HEAD].move.calls[-1] == {"stop": 0}  # the other unit is stopped


def test_sdk_errors_and_untrusted_positions_map_to_codes() -> None:
    sdk = FakeSdk()
    arm = EdelkroneArm(sdk, head_mac="00:00:00:00:00:09", jib_mac=JIB)
    with pytest.raises(RigError, match="sdk_not_found"):
        arm.connect(1.0)
    arm = EdelkroneArm(sdk, head_mac=HEAD, jib_mac=JIB)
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
    arm = EdelkroneArm(sdk, head_mac=HEAD, jib_mac=JIB)
    arm.connect(1.0)
    sdk.devices[HEAD].move.is_moving = None  # no reading yet
    assert arm.read().moving is True

    class NoPanSdk(FakeSdk):
        def connect(self, *, mac, timeout=20.0):
            device = FakeDevice(EdlSetup.PAN_TILT_AND_SLIDE, (RigAxis.TILT,))
            self.devices[mac] = device
            return device

    transport = EdelkroneTurntableTransport(NoPanSdk(), headone_mac=HEADONE)
    with pytest.raises(Exception, match="turntable_unit_has_no_pan_axis"):
        transport.open(1.0)


def test_units_left_moving_are_stopped_on_connect_and_stopped_before_disconnect() -> None:
    sdk = FakeSdk()
    sdk.moving_on_connect = {HEAD, JIB, HEADONE}  # an earlier session lost its link mid-move
    arm = EdelkroneArm(sdk, head_mac=HEAD, jib_mac=JIB)
    arm.connect(1.0)
    transport = EdelkroneTurntableTransport(sdk, headone_mac=HEADONE, sleeper=_no_sleep)
    transport.open(1.0)
    for mac in (HEAD, JIB, HEADONE):
        assert sdk.devices[mac].move.calls[0] == {"stop": 0}
    arm.disconnect()
    transport.close()
    for mac in (HEAD, JIB, HEADONE):
        device = sdk.devices[mac]
        assert device.move.calls[-1] == {"stop": 0} and device.connected is False


def test_stop_failure_does_not_keep_a_link_open() -> None:
    sdk = FakeSdk()
    arm = EdelkroneArm(sdk, head_mac=HEAD, jib_mac=JIB)
    arm.connect(1.0)

    def broken_stop(settle: float = 2.0) -> None:
        raise RuntimeError("stop failed")

    sdk.devices[JIB].move.stop = broken_stop  # type: ignore[method-assign]
    arm.disconnect()
    assert sdk.devices[JIB].connected is False and sdk.devices[HEAD].connected is False


class _Clock:
    def __init__(self) -> None:
        self.t = 0.0

    def now(self) -> float:
        return self.t

    def sleep(self, seconds: float) -> None:
        self.t += seconds


def test_a_failing_jib_close_still_stops_and_closes_the_head() -> None:
    sdk = FakeSdk()
    arm = EdelkroneArm(sdk, head_mac=HEAD, jib_mac=JIB)
    arm.connect(1.0)
    head, jib = sdk.devices[HEAD], sdk.devices[JIB]

    def broken_close() -> None:
        raise FakeError("dropped")

    jib.disconnect = broken_close  # type: ignore[method-assign]
    with pytest.raises(FakeError, match="dropped"):
        arm.disconnect()
    assert head.move.calls[-1] == {"stop": 0} and jib.move.calls[-1] == {"stop": 0}
    assert head.connected is False
    with pytest.raises(RigError, match="not_connected"):
        arm.read()  # both references cleared
    arm.disconnect()  # a second disconnect does nothing


def test_a_unit_that_keeps_moving_after_stop_is_refused_and_released() -> None:
    clock = _Clock()

    class StuckSdk(FakeSdk):
        def connect(self, *, mac, timeout=20.0):
            device = super().connect(mac=mac, timeout=timeout)
            device.move.stuck = mac == JIB
            return device

    stuck = StuckSdk()
    stuck.moving_on_connect = {JIB}
    arm = EdelkroneArm(stuck, head_mac=HEAD, jib_mac=JIB, clock=clock.now, sleeper=clock.sleep)
    with pytest.raises(RigError, match="unit_not_idle_on_connect"):
        arm.connect(1.0)
    assert stuck.devices[JIB].connected is False and stuck.devices[HEAD].connected is False
    assert 2.9 <= clock.t <= 3.5  # waited for the stop, bounded


def test_unexpected_error_after_connect_releases_the_link() -> None:
    class BadInfoSdk(FakeSdk):
        def connect(self, *, mac, timeout=20.0):
            device = super().connect(mac=mac, timeout=timeout)
            if mac == JIB:

                class BrokenInfo:
                    @property
                    def axes(self):
                        raise RuntimeError("firmware answered garbage")

                device.info = BrokenInfo()
            return device

    sdk = BadInfoSdk()
    arm = EdelkroneArm(sdk, head_mac=HEAD, jib_mac=JIB)
    with pytest.raises(RuntimeError, match="garbage"):
        arm.connect(1.0)
    assert sdk.devices[JIB].connected is False and sdk.devices[HEAD].connected is False
    assert sdk.devices[JIB].move.calls[-1] == {"stop": 0}


def test_addresses_are_compared_in_one_spelling_and_must_not_be_empty() -> None:
    with pytest.raises(RigError, match="unit_address_invalid"):
        EdelkroneArm(FakeSdk(), head_mac=HEAD, jib_mac=HEAD.lower())
    with pytest.raises(RigError, match="unit_address_invalid"):
        connect_edelkrone_station(
            head_mac=HEAD, jib_mac=JIB, headone_mac=" ", sdk=FakeSdk(), env=ON
        )
    with pytest.raises(RigError, match="unit_address_invalid"):
        connect_edelkrone_station(
            head_mac=HEAD, jib_mac=JIB, headone_mac=HEAD.lower(), sdk=FakeSdk(), env=ON
        )


def test_every_unit_is_stopped_before_any_link_is_closed() -> None:
    sdk = FakeSdk()
    arm = EdelkroneArm(sdk, head_mac=HEAD, jib_mac=JIB)
    arm.connect(1.0)
    events: list[str] = []
    for mac in (HEAD, JIB):
        device = sdk.devices[mac]
        device.move.stop = lambda settle=2.0, m=mac: events.append(f"stop {m}")  # type: ignore[method-assign]
        device.disconnect = lambda m=mac: events.append(f"close {m}")  # type: ignore[method-assign]
    arm.disconnect()
    assert [e.split()[0] for e in events] == ["stop", "stop", "close", "close"]


def test_a_failed_connect_reports_its_cause_even_if_closing_fails() -> None:
    class WrongJibSdk(FakeSdk):
        def connect(self, *, mac, timeout=20.0):
            device = super().connect(mac=mac, timeout=timeout)
            if mac == JIB:

                def broken_close() -> None:
                    raise FakeError("dropped")

                device.disconnect = broken_close  # type: ignore[method-assign]
            return device

    sdk = WrongJibSdk(jib_axes=(RigAxis.PAN,))
    with pytest.raises(RigError, match="layout_refused"):
        EdelkroneArm(sdk, head_mac=HEAD, jib_mac=JIB).connect(1.0)
    assert sdk.devices[HEAD].connected is False


def test_turntable_not_idle_on_connect_is_refused_and_released() -> None:
    clock = _Clock()

    class StuckSdk(FakeSdk):
        def connect(self, *, mac, timeout=20.0):
            device = super().connect(mac=mac, timeout=timeout)
            device.move.stuck = True
            return device

    sdk = StuckSdk()
    sdk.moving_on_connect = {HEADONE}
    transport = EdelkroneTurntableTransport(
        sdk, headone_mac=HEADONE, clock=clock.now, sleeper=clock.sleep
    )
    with pytest.raises(Exception, match="unit_not_idle_on_connect"):
        transport.open(1.0)
    assert sdk.devices[HEADONE].connected is False


def test_lowest_unit_battery_is_read_and_a_low_one_stops_before_moving() -> None:
    sdk = FakeSdk()
    rig = connect_edelkrone_station(
        head_mac=HEAD, jib_mac=JIB, headone_mac=HEADONE, sdk=sdk, env=ON
    )
    rig.arm._sleep = _no_sleep  # type: ignore[attr-defined]  # noqa: SLF001
    rig.turntable._t._sleep = _no_sleep  # type: ignore[attr-defined]  # noqa: SLF001
    assert rig.arm.read().battery_percent is None  # mains or not reported
    sdk.devices[HEAD].status.battery_percent = 64.0
    sdk.devices[JIB].status.battery_percent = 12.0
    assert rig.arm.read().battery_percent == 12.0
    sdk.devices[HEAD].status.battery_percent = float("nan")  # no usable reading: refused too
    assert math.isnan(rig.arm.read().battery_percent)
    rig.home()
    plan = plan_station_run(owner_recipe(), SYNTHETIC, BOTTLE_3L)
    with pytest.raises(RigError) as stopped:
        rig.execute(plan.steps[0])
    assert stopped.value.code == "battery_low" and rig.state is RigState.FAULT
    for unit in (HEAD, JIB):  # stopped, never sent anywhere
        assert all("stop" in call for call in sdk.devices[unit].move.calls)
