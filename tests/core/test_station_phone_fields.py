"""PL-0535: station fields on the phone remote capture (Windows side, no phone)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from packlab_core.camera_backend import (
    CameraRefusal,
    CameraSession,
    FakeCamera,
    PhoneRemoteCamera,
    StationShotFields,
)
from packlab_core.rig_kinematics import ProductEnvelope, plan_station_run
from packlab_core.station_recipe import StationRecipe
from packlab_core.station_run import SIMULATED_GEOMETRY, RunState, StationRunner, simulated_rig

SHOT = "station-shot:" + "a" * 64


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


class StationHub:
    """Answers each command at once; echoes the station shot id unless told not to."""

    def __init__(self, *, echo: bool = True, outcome: str = "captured") -> None:
        self.echo, self.outcome = echo, outcome
        self.calls: list[tuple[str, dict | None]] = []
        self._status = SimpleNamespace(
            scan_active=True, control_enabled=True, last_result=None, coverage_captured=0
        )

    def connected(self, device_id: str) -> bool:
        return True

    def status(self, device_id: str):
        return self._status

    def issue(self, device_id: str, action: str, **kwargs):
        station = kwargs.get("station")
        self.calls.append((action, station))
        command = SimpleNamespace(command_id=f"{len(self.calls):032x}", action=action)
        self._status.last_result = SimpleNamespace(
            command_id=command.command_id,
            outcome=self.outcome,
            reasons=(),
            shot_id=station["shot_id"] if station and self.echo else None,
            photo_id="ABCD-1234" if station and self.echo else None,
        )
        return command


def _camera(hub, tmp_path: Path) -> PhoneRemoteCamera:
    clock = FakeClock()
    camera = PhoneRemoteCamera(hub, "phone-1", clock=clock, sleeper=clock.sleep)
    camera.prepare(CameraSession(tmp_path))
    return camera


def test_station_fields_are_bounded() -> None:
    fields = StationShotFields(SHOT, 2, 15, 337.5, False)
    assert fields.wire() == {
        "shot_id": SHOT,
        "ring_index": 2,
        "stop_index": 15,
        "platter_deg": 337.5,
        "top_down": False,
    }
    for bad in (
        ("Station Shot", 0, 0, 0.0, False),  # upper case and a space
        ("", 0, 0, 0.0, False),
        ("s" * 97, 0, 0, 0.0, False),
        (SHOT, -1, 0, 0.0, False),
        (SHOT, 65, 0, 0.0, False),
        (SHOT, True, 0, 0.0, False),
        (SHOT, 0, 1024, 0.0, False),
        (SHOT, 0, 0, 360.0, False),
        (SHOT, 0, 0, -0.5, False),
        (SHOT, 0, 0, float("nan"), False),
        (SHOT, 0, 0, 0.0, 1),
    ):
        with pytest.raises(CameraRefusal, match="station_fields_invalid"):
            StationShotFields(*bad)


def test_reported_platter_angle_is_wrapped_and_top_down_keeps_the_plan() -> None:
    shot = SimpleNamespace(
        shot_id=SHOT, ring_index=1, stop_index=3, platter_deg=67.5, top_down=False
    )
    assert StationShotFields.from_shot(shot).platter_deg == 67.5
    assert StationShotFields.from_shot(shot, 67.49).platter_deg == pytest.approx(67.49)
    assert StationShotFields.from_shot(shot, 359.99999999).platter_deg == 0.0
    assert StationShotFields.from_shot(shot, -22.5).platter_deg == pytest.approx(337.5)
    top = SimpleNamespace(shot_id=SHOT, ring_index=5, stop_index=0, platter_deg=0.0, top_down=True)
    assert StationShotFields.from_shot(top, 12.0).platter_deg == 0.0  # platter not part of it


def test_phone_command_carries_station_fields_once(tmp_path: Path) -> None:
    hub = StationHub()
    camera = _camera(hub, tmp_path)
    camera.set_station_shot(StationShotFields(SHOT, 0, 4, 90.0, False))
    photo = camera.shoot(SHOT, 5.0)
    assert hub.calls[0] == ("capture", StationShotFields(SHOT, 0, 4, 90.0, False).wire())
    assert photo.detail["station"]["stop_index"] == 4
    assert photo.detail["photo_id"] == "ABCD-1234"
    # The fields were for that shot only: the next command is the plain PL-0429 one.
    camera.shoot("e10-s02", 5.0)
    assert hub.calls[1] == ("capture", None)


def test_plain_command_keeps_the_pl0429_call(tmp_path: Path) -> None:
    class OldHub(StationHub):
        def issue(self, device_id: str, action: str):  # the PL-0429 signature
            return super().issue(device_id, action)

    photo = _camera(OldHub(), tmp_path).shoot("e10-s01", 5.0)
    assert "station" not in photo.detail and "photo_id" not in photo.detail


def test_phone_without_station_mode_is_refused(tmp_path: Path) -> None:
    camera = _camera(StationHub(echo=False), tmp_path)
    camera.set_station_shot(StationShotFields(SHOT, 0, 0, 0.0, False))
    with pytest.raises(CameraRefusal, match="phone_station_mode_unsupported"):
        camera.shoot(SHOT, 5.0)


def test_station_fields_for_another_shot_are_refused_before_the_phone_shoots(
    tmp_path: Path,
) -> None:
    hub = StationHub()
    camera = _camera(hub, tmp_path)
    camera.set_station_shot(StationShotFields(SHOT, 0, 0, 0.0, False))
    with pytest.raises(CameraRefusal, match="station_shot_mismatch"):
        camera.shoot("station-shot:" + "b" * 64, 5.0)
    assert hub.calls == []


def test_phone_refusal_of_a_station_shot_is_a_refusal(tmp_path: Path) -> None:
    camera = _camera(StationHub(outcome="refused"), tmp_path)
    camera.set_station_shot(StationShotFields(SHOT, 0, 0, 0.0, False))
    with pytest.raises(CameraRefusal, match="phone_refused"):
        camera.shoot(SHOT, 5.0)


class AimedCamera(FakeCamera):
    """FakeCamera that records the station fields the runner sends (SYNTHETIC images)."""

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self.aimed: list[StationShotFields] = []

    def set_station_shot(self, fields: StationShotFields) -> None:
        self.aimed.append(fields)


def test_station_run_sends_each_shot_its_fields(tmp_path: Path) -> None:
    recipe = StationRecipe.create((20.0, 40.0), 4)  # 2 rings x 4 stops + top-down
    plan = plan_station_run(recipe, SIMULATED_GEOMETRY, ProductEnvelope(80.0, 400.0))
    camera = AimedCamera(seed=1)
    runner = StationRunner(simulated_rig(), camera, plan, tmp_path / "run")
    runner.home()
    assert runner.run() is RunState.COMPLETE
    shots = [progress.shot for progress in runner.shots]
    assert [f.shot_id for f in camera.aimed] == [s.shot_id for s in shots]
    assert [(f.ring_index, f.stop_index, f.top_down) for f in camera.aimed] == [
        (s.ring_index, s.stop_index, s.top_down) for s in shots
    ]
    for fields, shot in zip(camera.aimed, shots, strict=True):
        assert 0.0 <= fields.platter_deg < 360.0
        if shot.top_down:
            assert fields.platter_deg == shot.platter_deg
        else:  # the angle the simulated platter reported (it carries a small error)
            gap = abs((fields.platter_deg - shot.platter_deg + 180.0) % 360.0 - 180.0)
            assert gap < 0.5


def test_plain_camera_is_not_sent_station_fields(tmp_path: Path) -> None:
    recipe = StationRecipe.create((20.0,), 3)
    plan = plan_station_run(recipe, SIMULATED_GEOMETRY, ProductEnvelope(80.0, 400.0))
    runner = StationRunner(simulated_rig(), FakeCamera(seed=1), plan, tmp_path / "run")
    runner.home()
    assert runner.run() is RunState.COMPLETE  # FakeCamera has no set_station_shot
