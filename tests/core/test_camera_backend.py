"""PL-0528: camera backends (fake, hot folder, digiCamControl trigger, phone remote)."""

from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from packlab_core.camera_backend import (
    CameraRefusal,
    CameraSession,
    FakeCamera,
    HotFolderCamera,
    PhoneRemoteCamera,
    digicamcontrol_trigger,
    edelkrone_shutter_trigger,
    run_folder_manifest,
)
from packlab_core.station_recipe import owner_recipe


class FakeClock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t

    def sleep(self, seconds: float) -> None:
        self.t += seconds


def test_fake_camera_writes_81_distinct_synthetic_pngs(tmp_path: Path) -> None:
    camera = FakeCamera(seed=3)
    camera.prepare(CameraSession(tmp_path / "run"))
    photos = [camera.shoot(shot.shot_id, 1.0) for shot in owner_recipe().shots()]
    assert len({p.sha256 for p in photos}) == 81
    assert all(
        p.synthetic and p.path and p.path.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n" for p in photos
    )
    manifest = run_folder_manifest(photos)
    assert manifest["photo_count"] == 81 and manifest["synthetic"] is True
    camera.fail_on_shot = 82
    with pytest.raises(CameraRefusal, match="camera_refused"):
        camera.shoot("extra", 1.0)
    camera.finish()
    with pytest.raises(CameraRefusal, match="camera_not_prepared"):
        camera.shoot("after-finish", 1.0)


def _hot_folder(tmp_path: Path, trigger) -> tuple[HotFolderCamera, Path, FakeClock]:
    watch = tmp_path / "camera-out"
    watch.mkdir(parents=True)
    (watch / "OLD_0001.JPG").write_bytes(b"old photo")  # already there: never paired
    clock = FakeClock()
    camera = HotFolderCamera(watch, trigger=trigger(watch), clock=clock, sleeper=clock.sleep)
    camera.prepare(CameraSession(tmp_path / "run"))
    return camera, watch, clock


def test_hot_folder_pairs_one_new_image_and_keeps_raw_beside_it(tmp_path: Path) -> None:
    counter = {"n": 0}

    def trigger(watch: Path):
        def fire() -> None:
            counter["n"] += 1
            (watch / f"IMG_{counter['n']:04d}.JPG").write_bytes(
                b"\xff\xd8\xff\xdajpeg %d\xff\xd9" % counter["n"]
            )
            (watch / f"IMG_{counter['n']:04d}.CR3").write_bytes(b"raw %d" % counter["n"])

        return fire

    camera, watch, _clock = _hot_folder(tmp_path, trigger)
    first = camera.shoot("e10-s01", 5.0)
    second = camera.shoot("e10-s02", 5.0)
    assert first.path is not None and first.path.name == "001_e10-s01.jpg"
    assert first.raw_path is not None and first.raw_path.name == "001_e10-s01.cr3"
    assert first.path.read_bytes().endswith(
        b"jpeg 1\xff\xd9"
    ) and second.path.read_bytes().endswith(b"jpeg 2\xff\xd9")
    assert (watch / "IMG_0001.JPG").exists()  # copied, never moved
    assert first.detail["source_file"] == "IMG_0001.JPG"


def test_hot_folder_refuses_missing_and_extra_photos(tmp_path: Path) -> None:
    camera, _watch, clock = _hot_folder(tmp_path, lambda watch: lambda: None)
    with pytest.raises(CameraRefusal, match="photo_missing"):
        camera.shoot("e10-s01", 2.0)
    assert clock.t >= 2.0

    def double(watch: Path):
        def fire() -> None:
            (watch / "A.JPG").write_bytes(b"a")
            (watch / "B.JPG").write_bytes(b"b")

        return fire

    camera, _watch, _clock = _hot_folder(tmp_path / "x", double)
    with pytest.raises(CameraRefusal, match="extra_photo"):
        camera.shoot("e10-s01", 2.0)


def test_hot_folder_trigger_failure_and_missing_folder(tmp_path: Path) -> None:
    def broken(watch: Path):
        def fire() -> None:
            raise OSError("cable unplugged")

        return fire

    camera, watch, _clock = _hot_folder(tmp_path, broken)
    with pytest.raises(CameraRefusal, match="trigger_failed"):
        camera.shoot("e10-s01", 2.0)
    for item in watch.iterdir():
        item.unlink()
    watch.rmdir()
    with pytest.raises(CameraRefusal, match="watch_folder_missing"):
        camera.shoot("e10-s02", 2.0)


def test_digicamcontrol_trigger_runs_remote_capture_and_maps_failures() -> None:
    calls = []

    def ok(args, **kwargs):
        calls.append((args, kwargs))
        return SimpleNamespace(returncode=0)

    digicamcontrol_trigger(Path("C:/Tools/CameraControlRemoteCmd.exe"), runner=ok)()
    assert calls[0][0][-2:] == ["/c", "capture"] and calls[0][1]["timeout"] == 20.0

    def failing(args, **kwargs):
        return SimpleNamespace(returncode=3)

    with pytest.raises(CameraRefusal, match="digicamcontrol_failed"):
        digicamcontrol_trigger(Path("C:/Tools/x.exe"), runner=failing)()

    def missing(args, **kwargs):
        raise FileNotFoundError(args[0])

    with pytest.raises(CameraRefusal, match="digicamcontrol_not_found"):
        digicamcontrol_trigger(Path("C:/Tools/x.exe"), runner=missing)()

    def slow(args, **kwargs):
        raise subprocess.TimeoutExpired(args, 20)

    with pytest.raises(CameraRefusal, match="digicamcontrol_timeout"):
        digicamcontrol_trigger(Path("C:/Tools/x.exe"), runner=slow)()


def test_edelkrone_shutter_trigger_fires_the_head_signal() -> None:
    fired = []
    device = SimpleNamespace(settings=SimpleNamespace(fire_shutter=lambda: fired.append(1)))
    edelkrone_shutter_trigger(device)()
    assert fired == [1]


class FakeHub:
    def __init__(self, outcome: str = "captured", *, connected: bool = True) -> None:
        self.outcome, self._connected, self.issued = outcome, connected, []
        self._status = SimpleNamespace(
            scan_active=True, control_enabled=True, last_result=None, coverage_captured=0
        )
        self.answer = True

    def connected(self, device_id: str) -> bool:
        return self._connected

    def status(self, device_id: str):
        return self._status

    def issue(self, device_id: str, action: str):
        command = SimpleNamespace(command_id=f"{len(self.issued):032x}", action=action)
        self.issued.append(command)
        if self.answer:
            self._status.last_result = SimpleNamespace(
                command_id=command.command_id,
                outcome=self.outcome,
                reasons=("not_sharp",) if self.outcome == "refused" else (),
            )
            self._status.coverage_captured += 1
        return command


def test_phone_remote_camera_waits_for_the_result_of_its_own_command(tmp_path: Path) -> None:
    clock = FakeClock()
    hub = FakeHub()
    camera = PhoneRemoteCamera(hub, "phone-1", clock=clock, sleeper=clock.sleep)
    camera.prepare(CameraSession(tmp_path))
    photo = camera.shoot("e10-s01", 5.0)
    assert photo.path is None and photo.detail["file"] == "arrives_with_phone_package"
    assert hub.issued[0].action == "capture"

    refused = PhoneRemoteCamera(FakeHub("refused"), "phone-1", clock=clock, sleeper=clock.sleep)
    refused.prepare(CameraSession(tmp_path))
    with pytest.raises(CameraRefusal, match="phone_refused: not_sharp"):
        refused.shoot("e10-s01", 5.0)

    silent_hub = FakeHub()
    silent_hub.answer = False
    silent = PhoneRemoteCamera(silent_hub, "phone-1", clock=clock, sleeper=clock.sleep)
    silent.prepare(CameraSession(tmp_path))
    with pytest.raises(CameraRefusal, match="phone_result_timeout"):
        silent.shoot("e10-s01", 1.0)

    with pytest.raises(CameraRefusal, match="phone_not_connected"):
        PhoneRemoteCamera(FakeHub(connected=False), "phone-1").prepare(CameraSession(tmp_path))


JPEG = b"\xff\xd8\xff\xda synthetic test bytes \xff\xd9"


def test_hot_folder_refuses_a_stray_file_before_firing(tmp_path: Path) -> None:
    watch, fired = tmp_path / "watch", []
    watch.mkdir()
    camera = HotFolderCamera(watch, trigger=lambda: fired.append(1), poll_s=0.01, stable_polls=1)
    camera.prepare(CameraSession(tmp_path / "run"))
    (watch / "LATE_0001.JPG").write_bytes(JPEG)  # late file from an earlier shot
    with pytest.raises(CameraRefusal, match="unexpected_photo_before_trigger"):
        camera.shoot("s2", 1.0)
    assert fired == []


def test_hot_folder_waits_for_a_complete_file_and_never_changes_originals(tmp_path: Path) -> None:
    watch = tmp_path / "watch"
    watch.mkdir()
    (watch / "OLD.JPG").write_bytes(JPEG)
    calls = {"n": 0}

    def sleeper(_s: float) -> None:
        calls["n"] += 1
        if calls["n"] == 3:  # the camera finishes writing the file
            (watch / "IMG.JPG").write_bytes(JPEG)

    camera = HotFolderCamera(
        watch,
        trigger=lambda: (watch / "IMG.JPG").write_bytes(JPEG[:6]),  # half written
        poll_s=0.01,
        stable_polls=1,
        sleeper=sleeper,
    )
    camera.prepare(CameraSession(tmp_path / "run"))
    photo = camera.shoot("s1", 5.0)
    assert photo.path is not None and photo.path.read_bytes() == JPEG
    assert (watch / "IMG.JPG").read_bytes() == JPEG and (watch / "OLD.JPG").read_bytes() == JPEG
    assert photo.detail["source_file"] == "IMG.JPG"


def test_zero_byte_photo_times_out_and_run_folder_reuse_is_refused(tmp_path: Path) -> None:
    watch = tmp_path / "watch"
    watch.mkdir()
    camera = HotFolderCamera(
        watch, trigger=lambda: (watch / "E.JPG").write_bytes(b""), poll_s=0.01, stable_polls=1
    )
    camera.prepare(CameraSession(tmp_path / "run"))
    with pytest.raises(CameraRefusal, match="photo_missing"):
        camera.shoot("s1", 0.2)
    with pytest.raises(CameraRefusal, match="timeout_invalid"):
        camera.shoot("s2", float("nan"))
    fake = FakeCamera()
    fake.prepare(CameraSession(tmp_path / "fake"))
    fake.shoot("s1", 1.0)
    with pytest.raises(CameraRefusal, match="run_folder_not_empty"):
        FakeCamera().prepare(CameraSession(tmp_path / "fake"))
    with pytest.raises(CameraRefusal, match="run_folder_is_watch_folder"):
        HotFolderCamera(watch).prepare(CameraSession(watch))
    with pytest.raises(CameraRefusal, match="digicamcontrol_path_not_absolute"):
        digicamcontrol_trigger(Path("x.exe"))


def test_jpeg_cut_after_its_thumbnail_is_not_complete(tmp_path: Path) -> None:
    from packlab_core.camera_backend import _image_complete

    thumbnail = b"\xff\xd8\xff\xe1 exif \xff\xd8\xff\xda thumb \xff\xd9"
    cut = tmp_path / "cut.jpg"
    cut.write_bytes(thumbnail)
    full = tmp_path / "full.jpg"
    full.write_bytes(thumbnail + b" \xff\xda main scan \xff\xd9")
    assert not _image_complete(cut) and _image_complete(full)


def test_phone_timeout_is_checked_before_the_phone_shoots(tmp_path: Path) -> None:
    issued = []

    class Hub:
        def issue(self, *_args):
            issued.append(1)

    camera = PhoneRemoteCamera(Hub(), "phone-1")
    camera._session = CameraSession(tmp_path)  # prepared
    with pytest.raises(CameraRefusal, match="timeout_invalid"):
        camera.shoot("s1", float("nan"))
    assert issued == []
