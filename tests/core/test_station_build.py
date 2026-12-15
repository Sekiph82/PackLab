"""PL-0530: what a build needs from a capture-station package (synthetic FakeCamera runs)."""

from __future__ import annotations

import json
import struct
import zipfile
import zlib
from pathlib import Path

import pytest
from test_station_package import CAMERA, _run

from packlab_core.station_build import (
    StationBuildError,
    check_station_build,
    mask_path,
    read_station_run,
    station_match_pairs,
)
from packlab_core.station_package import StationPackageError, image_size, write_station_package
from packlab_core.station_recipe import StationRecipe, owner_recipe


def png(width: int, height: int, *, color_type: int = 0) -> bytes:
    """A tiny PNG: grayscale (type 0, object = 255 in the middle) or RGB (type 2)."""
    channels = 1 if color_type == 0 else 3
    rows = b"".join(
        b"\x00"
        + bytes(255 if width // 4 <= x < 3 * width // 4 else 0 for x in range(width)) * channels
        for _y in range(height)
    )

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    header = struct.pack(">IIBBBBB", width, height, 8, color_type, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(rows))
        + chunk(b"IEND", b"")
    )


def write_run(
    tmp_path: Path,
    recipe: StationRecipe,
    *,
    masked: bool = True,
    run_log: tuple[dict, ...] = (),
    name: str = "run",
    poses: bool = False,
) -> Path:
    records = _run(tmp_path / name, recipe, poses=poses)
    masks = {}
    if masked:
        for record in records:
            size = image_size(record.photo.path.read_bytes())
            assert size is not None
            masks[record.shot.shot_id] = png(*size)
    return write_station_package(
        tmp_path / name / "run.packscan",
        capture_id=f"station-{name}",
        recipe=recipe,
        device=CAMERA,
        records=records,
        run_log=run_log,
        masks=masks,
        target_height_mm=200.0 if poses else None,
    )


def test_masked_owner_run_gives_recipe_rings_and_passes(tmp_path: Path) -> None:
    recipe = owner_recipe()
    run = read_station_run(write_run(tmp_path, recipe))
    assert run is not None and run.shot_count == 81 and len(run.shots) == 81
    assert run.stops_per_ring == 16 and run.ring_count == 5
    rings = run.rings()
    assert sorted(set(ring for ring, _stop in rings.values())) == [0, 1, 2, 3, 4, 5]
    top = [image for image, (ring, _stop) in rings.items() if ring == 5]
    assert len(top) == 1  # the top-down shot sits on the ring above the last
    assert run.masks() == {image: mask_path(image) for image in rings}
    facts = check_station_build(run)
    assert facts == {
        "station_recipe_id": recipe.recipe_id,
        "station_shots": 81,
        "station_shot_count": 81,
        "station_partial_accepted": False,
        "station_masks_sha256": run.masks_digest,
        "station_masks_from_package": 81,
        "station_masks_to_make": 0,
        "station_pose_priors": 0,
    }
    assert len(run.mask_sha256) == 81 and len(run.masks_digest) == 64
    assert run.has_top_down


def test_unmasked_photos_are_left_for_the_build_to_mask(tmp_path: Path) -> None:
    run = read_station_run(write_run(tmp_path, StationRecipe.create((30.0,), 4), masked=False))
    assert run is not None and len(run.unmasked_images) == 5 and run.masks() == {}
    facts = check_station_build(run)
    assert facts["station_masks_from_package"] == 0 and facts["station_masks_to_make"] == 5


def test_planned_poses_give_camera_centre_priors_in_mm(tmp_path: Path) -> None:
    recipe = owner_recipe()
    package = write_run(tmp_path, recipe, poses=True)
    run = read_station_run(package)
    assert run is not None
    priors = run.priors()
    assert len(priors) == 81 and check_station_build(run)["station_pose_priors"] == 81
    with zipfile.ZipFile(package) as archive:
        record = json.loads(archive.read("metadata/station.json"))
        photos = json.loads(archive.read("metadata/photos.json"))["photos"]
    image_of = {p["photo_id"]: p["image_path"] for p in photos}
    for item in record["photos"]:
        matrix = item["camera_pose_prior"]["camera_to_object"]
        assert priors[image_of[item["photo_id"]]] == (matrix[3], matrix[7], matrix[11])
    # every ring camera sits above the platter and outside the product's axis
    assert all(z > 0 for _x, _y, z in priors.values())
    radii = {round((x * x + y * y) ** 0.5, 6) for x, y, _z in priors.values()}
    assert len(radii) > 1
    no_poses = read_station_run(write_run(tmp_path, recipe, name="plain"))
    assert no_poses is not None and no_poses.priors() == {}


def test_a_malformed_pose_prior_makes_the_record_invalid(tmp_path: Path) -> None:
    package = write_run(tmp_path, StationRecipe.create((30.0,), 4), poses=True)
    with zipfile.ZipFile(package) as archive:
        files = {name: archive.read(name) for name in archive.namelist()}
    record = json.loads(files["metadata/station.json"])
    record["photos"][1]["camera_pose_prior"]["units"] = "m"
    files["metadata/station.json"] = json.dumps(record).encode("utf-8")
    broken = tmp_path / "broken.packscan"
    with zipfile.ZipFile(broken, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    with pytest.raises(StationBuildError) as caught:
        read_station_run(broken)
    assert caught.value.code == "station_record_invalid"


def test_failed_shot_needs_an_explicit_accept_that_is_recorded(tmp_path: Path) -> None:
    log = ({"event": "shot_failed", "shot_id": "e30-s02"}, {"event": "homed"})
    run = read_station_run(write_run(tmp_path, StationRecipe.create((30.0,), 4), run_log=log))
    assert run is not None and run.failed_shots == ("e30-s02",)
    with pytest.raises(StationBuildError) as caught:
        check_station_build(run)
    assert caught.value.code == "station_run_incomplete" and "1 failed" in caught.value.detail
    assert check_station_build(run, accept_partial=True)["station_partial_accepted"] is True


def test_other_capture_modes_are_not_station_runs(tmp_path: Path) -> None:
    package = tmp_path / "phone.packscan"
    with zipfile.ZipFile(package, "w") as archive:
        archive.writestr("manifest.json", json.dumps({"capture_mode": {"mode": "freehand"}}))
    assert read_station_run(package) is None


def test_unreadable_station_record_is_refused(tmp_path: Path) -> None:
    package = tmp_path / "broken.packscan"
    manifest = {"capture_mode": {"mode": "station", "parameters": {"station_record": "x.json"}}}
    with zipfile.ZipFile(package, "w") as archive:
        archive.writestr("manifest.json", json.dumps(manifest))
    with pytest.raises(StationBuildError) as caught:
        read_station_run(package)
    assert caught.value.code == "station_record_invalid"
    # not readable as a package at all: not called a station package (the build reports it)
    assert read_station_run(tmp_path / "missing.packscan") is None
    (tmp_path / "junk.packscan").write_bytes(b"not a zip")
    assert read_station_run(tmp_path / "junk.packscan") is None


def test_writer_refuses_bad_masks(tmp_path: Path) -> None:
    recipe = StationRecipe.create((30.0,), 3, top_down=False)
    records = _run(tmp_path / "w", recipe, poses=False)
    size = image_size(records[0].photo.path.read_bytes())
    assert size is not None
    cases = {
        "mask_invalid": {records[0].shot.shot_id: png(size[0], size[1] + 1)},
        "mask_invalid_rgb": {records[0].shot.shot_id: png(*size, color_type=2)},
        "mask_for_unknown_shot": {"nope": png(*size)},
    }
    for label, masks in cases.items():
        with pytest.raises(StationPackageError) as caught:
            write_station_package(
                tmp_path / f"{label}.packscan",
                capture_id="station-bad",
                recipe=recipe,
                device=CAMERA,
                records=records,
                masks=masks,
            )
        assert caught.value.code == label.removesuffix("_rgb")


def test_station_pairs_follow_rings_stops_and_the_top_down_shot() -> None:
    stops = 6
    rings = [(r, s) for r in range(2) for s in range(stops)] + [(2, 0)]
    pairs = set(station_match_pairs(rings, stops, top_down_ring=2))
    assert all(i < j for i, j in pairs)
    assert (0, 5) in pairs and (0, 4) in pairs  # ring wrap: stop 0 meets stops 5 and 4
    assert (0, 3) not in pairs  # three stops away
    assert {(0, 6), (0, 7), (0, 11)} <= pairs  # same and neighbouring stop in the ring above
    assert (0, 8) not in pairs
    top = len(rings) - 1
    assert {(i, top) for i in range(6, 12)} <= pairs  # top-down meets every top-ring photo
    assert not any(top in pair for pair in pairs if min(pair) < 6)


def test_a_short_last_ring_is_not_taken_for_a_top_down_shot() -> None:
    stops = 8
    rings = [(r, s) for r in range(2) for s in range(stops)] + [(2, 0), (2, 1), (2, 2)]
    flagged = set(station_match_pairs(rings, stops, top_down_ring=2))
    plain = set(station_match_pairs(rings, stops))
    assert len(flagged) > len(plain)
    assert (8, 16) in plain and (11, 16) not in plain  # ring 2 stop 0: only stops 7, 0, 1 below
    assert (11, 16) in flagged  # a real top-down shot meets the whole ring below
