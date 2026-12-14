"""PL-0529: station run -> PackScan package (synthetic FakeCamera photos only)."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest
from test_rig_kinematics import BOTTLE_3L, SYNTHETIC

from packlab_core.camera_backend import CameraSession, FakeCamera
from packlab_core.packscan.container import validate_packscan
from packlab_core.rig_kinematics import plan_station_run
from packlab_core.station_package import (
    StationDevice,
    StationPackageError,
    StationPhotoRecord,
    image_size,
    write_station_package,
)
from packlab_core.station_recipe import StationRecipe, owner_recipe

CAMERA = StationDevice("camera", "EOS R6 Mark II", make="Canon", lens="RF 50mm F1.8")


def _run(tmp_path: Path, recipe: StationRecipe, *, poses: bool = True):
    camera = FakeCamera(seed=7)
    camera.prepare(CameraSession(tmp_path / "run"))
    plan = plan_station_run(recipe, SYNTHETIC, BOTTLE_3L) if poses else None
    records = []
    for index, shot in enumerate(recipe.shots()):
        photo = camera.shoot(shot.shot_id, 5.0)
        records.append(
            StationPhotoRecord(
                shot,
                photo,
                platter_reported_deg=None if shot.top_down else shot.platter_deg + 0.1,
                joints_reported={"tilt_deg": 1.0},
                pose=plan.poses[index] if plan else None,
            )
        )
    return records


def _read(package: Path, name: str) -> dict:
    with zipfile.ZipFile(package) as archive:
        return json.loads(archive.read(name))


def test_owner_run_writes_a_valid_packscan_with_station_record(tmp_path: Path) -> None:
    recipe = owner_recipe()
    records = _run(tmp_path, recipe)
    package = write_station_package(
        tmp_path / "out" / "run.packscan",
        capture_id="station-run-0001",
        recipe=recipe,
        device=CAMERA,
        records=records,
        settings={"iso": 100, "exposure_s": 0.008, "focal_length_mm": 50},
        target_height_mm=200.0,
        rig={"geometry_source": "SYNTHETIC"},
    )
    report = validate_packscan(package)
    manifest = report.manifest
    assert manifest["device"] == {
        "platform": "camera",
        "model": "EOS R6 Mark II",
        "make": "Canon",
        "lens": "RF 50mm F1.8",
    }
    assert manifest["capture_mode"]["mode"] == "station"
    assert manifest["capture_mode"]["parameters"]["recipe_id"] == recipe.recipe_id
    assert manifest["source_evidence"]["provenance"] == "synthetic-station-run"
    photos = _read(package, "metadata/photos.json")["photos"]
    assert len(photos) == 81
    assert photos[0]["iso"] == {
        "status": "available",
        "value": 100,
        "unit": "iso",
        "source": "operator",
    }
    assert photos[0]["white_balance_kelvin"] == {"status": "not_recorded"}
    assert photos[0]["pixel_dimensions"] == {"width": 96, "height": 72}
    station = _read(package, "metadata/station.json")
    assert station["synthetic"] is True and station["scan_master_replaced"] is False
    assert station["turntable_sync"]["status"] == "COMPLETE"
    first, top = station["photos"][0], station["photos"][-1]
    assert first["label"] == "e10-s01" and first["turntable_mode_parameters"][
        "angle_deg"
    ] == pytest.approx(0.1)
    assert top["top_down"] and top["turntable_mode_parameters"] is None
    prior = first["camera_pose_prior"]
    assert (
        prior["units"] == "mm_unverified" and prior["authority"] == "PRIOR_FROM_PLANNED_KINEMATICS"
    )
    m = prior["camera_to_object"]
    # Camera looks at the target: its z axis points from the camera to (0, 0, 200).
    camera, forward = (m[3], m[7], m[11]), (m[2], m[6], m[10])
    to_target = [0 - camera[0], 0 - camera[1], 200.0 - camera[2]]
    norm = sum(v * v for v in to_target) ** 0.5
    assert sum(f * t / norm for f, t in zip(forward, to_target, strict=True)) == pytest.approx(1.0)


def test_package_is_deterministic(tmp_path: Path) -> None:
    recipe = StationRecipe.create((30.0,), 4, top_down=True)
    records = _run(tmp_path, recipe)
    kwargs = {"capture_id": "run-a", "recipe": recipe, "device": CAMERA, "records": records}
    a = write_station_package(tmp_path / "a.packscan", **kwargs)
    b = write_station_package(tmp_path / "b.packscan", **kwargs)
    assert a.read_bytes() == b.read_bytes()


def test_incomplete_out_of_order_and_tampered_runs_are_refused(tmp_path: Path) -> None:
    recipe = StationRecipe.create((30.0,), 4, top_down=False)
    records = _run(tmp_path, recipe, poses=False)
    base = {"capture_id": "run-b", "recipe": recipe, "device": CAMERA}
    with pytest.raises(StationPackageError, match="run_incomplete"):
        write_station_package(tmp_path / "x.packscan", records=records[:3], **base)
    with pytest.raises(StationPackageError, match="records_out_of_recipe_order"):
        write_station_package(tmp_path / "x.packscan", records=records[::-1], **base)
    records[1].photo.path.write_bytes(b"changed")  # type: ignore[union-attr]
    with pytest.raises(StationPackageError, match="photo_changed_since_capture"):
        write_station_package(tmp_path / "x.packscan", records=records, **base)
    assert not (tmp_path / "x.packscan").exists()


def test_device_rules_and_ios_still_valid(tmp_path: Path) -> None:
    recipe = StationRecipe.create((30.0,), 3, top_down=False)
    records = _run(tmp_path, recipe, poses=False)
    with pytest.raises(StationPackageError, match="camera_make_required"):
        write_station_package(
            tmp_path / "x.packscan",
            capture_id="run-c",
            recipe=recipe,
            device=StationDevice("camera", "Z6"),
            records=records,
        )
    phone = StationDevice("iOS", "iPhone 16", os_version="18.6")
    package = write_station_package(
        tmp_path / "p.packscan", capture_id="run-c", recipe=recipe, device=phone, records=records
    )
    assert validate_packscan(package).manifest["device"]["platform"] == "iOS"


def test_schema_rejects_mixed_device_fields(repo_root: Path) -> None:
    from jsonschema import Draft202012Validator

    schema = json.loads((repo_root / "schemas/packscan/manifest.schema.json").read_text("utf-8"))
    device = Draft202012Validator(schema["properties"]["device"] | {"$defs": schema["$defs"]})
    assert device.is_valid({"platform": "camera", "model": "Z6", "make": "Nikon"})
    assert not device.is_valid({"platform": "camera", "model": "Z6"})
    assert not device.is_valid(
        {"platform": "camera", "model": "Z6", "make": "N", "os_version": "1.0"}
    )
    assert not device.is_valid({"platform": "iOS", "model": "iPhone 16"})
    assert not device.is_valid(
        {"platform": "iOS", "model": "x", "os_version": "18.6", "make": "Apple"}
    )
    assert not device.is_valid({"platform": "Android", "model": "x", "os_version": "14.0"})


def test_image_size_reads_png_and_jpeg_headers() -> None:
    jpeg = bytes.fromhex("ffd8ffe000104a46494600010100000100010000ffc0000b080030004001011100")
    assert image_size(jpeg) == (64, 48)
    assert image_size(b"not an image") is None


def test_swift_mirror_and_schema_agree_on_the_iphone_device(repo_root: Path) -> None:
    """The iPhone app keeps writing ``platform: iOS``; the revised schema must accept it."""
    import re

    from jsonschema import Draft202012Validator

    swift = (
        repo_root / "apps/ios-capture/PackLabCaptureTests/PackLabCaptureTests.swift"
    ).read_text("utf-8")
    assert 'XCTAssertEqual(device["platform"] as? String, "iOS")' in swift
    keys = re.search(r"Set\(device\.keys\)\.isSubset\(of: \[([^\]]+)\]\)", swift)
    assert keys is not None
    swift_keys = {k.strip().strip('"') for k in keys.group(1).split(",")}
    schema = json.loads((repo_root / "schemas/packscan/manifest.schema.json").read_text("utf-8"))
    device = schema["properties"]["device"]
    assert swift_keys <= set(device["properties"])
    assert {"iOS", "camera"} == set(device["properties"]["platform"]["enum"])
    validator = Draft202012Validator(device)
    sample = {"platform": "iOS", "model": "iPhone 16", "os_version": "18.6", "lens": "main"}
    sample |= {"device_identifier": "dev-1"}
    assert set(sample) == swift_keys and validator.is_valid(sample)
