"""PL-0530: Studio builds of capture-station packages (synthetic FakeCamera runs, fake engines)."""

from __future__ import annotations

import hashlib
import json
import math
import sqlite3
import struct
import zipfile
import zlib
from pathlib import Path

import cv2
import numpy as np
import pytest
from tests.studio.test_build_fast_preset import _context, _plan
from tests.studio.test_build_model import FakeBackend, _import, _pump, _window

from packlab_core.camera_backend import CameraSession, FakeCamera
from packlab_core.reconstruction import ReconstructionStageResult, StageStatus
from packlab_core.station_package import (
    StationDevice,
    StationPhotoRecord,
    image_size,
    write_station_package,
)
from packlab_core.station_recipe import StationRecipe, owner_recipe
from packlab_studio import build_model, i18n
from packlab_studio.build_model import (
    STATION_MASKS,
    STATION_MATCHING,
    STATION_PRIOR_STD_MM,
    BuildModelError,
    fast_match_pairs,
    station_fast_pairs,
    write_position_priors,
)

CAMERA = StationDevice("camera", "EOS R6 Mark II", make="Canon", lens="RF 50mm F1.8")
RECIPE = StationRecipe.create((20.0, 40.0), 6)  # 2 rings x 6 stops + top-down = 13 shots


def _png(width: int, height: int) -> bytes:
    rows = b"".join(b"\x00" + bytes([255]) * width for _y in range(height))

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    header = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(rows))
        + chunk(b"IEND", b"")
    )


def station_package(
    folder: Path,
    *,
    masked: bool = True,
    failed: bool = False,
    name: str = "run",
    recipe: StationRecipe = RECIPE,
) -> Path:
    camera = FakeCamera(seed=3)
    camera.prepare(CameraSession(folder / name))
    records, masks = [], {}
    for shot in recipe.shots():
        photo = camera.shoot(shot.shot_id, 5.0)
        records.append(
            StationPhotoRecord(
                shot, photo, platter_reported_deg=None if shot.top_down else shot.platter_deg
            )
        )
        size = image_size(photo.path.read_bytes())
        assert size is not None
        masks[shot.shot_id] = _png(*size)
    log = ({"event": "shot_failed", "shot_id": records[2].shot.shot_id},) if failed else ()
    return write_station_package(
        folder / f"{name}.packscan",
        capture_id=f"station-{name}",
        recipe=recipe,
        device=CAMERA,
        records=records,
        run_log=log,
        masks=masks if masked else None,
    )


def test_inbox_shows_the_camera_and_builds_an_unmasked_run_with_masks_to_make(
    monkeypatch, tmp_path: Path
) -> None:
    package = station_package(tmp_path / "pkg", masked=False)
    app, window, inbox, builds = _window(monkeypatch, tmp_path, FakeBackend())
    recorded: list[dict] = []
    work = window.build_model._work

    def spy(*args):
        recorded.append(args[-1])
        work(*args)

    window.build_model._work = spy  # type: ignore[method-assign]
    try:
        _import(inbox, package)
        entry = inbox.session.entries()[0]
        assert entry.device_model == "Canon EOS R6 Mark II" and entry.capture_mode == "station"
        _pump(app, lambda: builds.result is not None)
        assert recorded[0]["station_masks_to_make"] == 13
        assert recorded[0]["station_masks_from_package"] == 0
        assert recorded[0]["object_masks"] == STATION_MASKS
    finally:
        window.close()
        app.processEvents()


def test_partial_run_builds_only_after_a_yes_and_records_it(monkeypatch, tmp_path: Path) -> None:
    package = station_package(tmp_path / "pkg", failed=True)
    digest = hashlib.sha256(package.read_bytes()).hexdigest()
    app, window, inbox, builds = _window(monkeypatch, tmp_path, FakeBackend())
    try:
        asked: list[str] = []
        window.confirm_partial_station = lambda text: asked.append(text) or False
        _import(inbox, package)
        assert len(asked) == 1 and "1 failed" in asked[0]
        assert window.job_manager.jobs() == ()
        window.confirm_partial_station = lambda text: asked.append(text) or True
        recorded: list[dict] = []
        work = window.build_model._work

        def spy(*args):
            recorded.append(args[-1])
            work(*args)

        window.build_model._work = spy  # type: ignore[method-assign]
        job_id = window.start_build("station-run", digest, navigate=False)
        assert job_id is not None and len(asked) == 2
        _pump(app, lambda: builds.result is not None)
        configuration = recorded[0]
        assert configuration["station_partial_accepted"] is True
        assert configuration["object_masks"] == STATION_MASKS
        assert configuration["matching"] == STATION_MATCHING
    finally:
        window.close()
        app.processEvents()


def test_fast_plan_takes_rings_from_the_record_and_masks_from_the_package(
    monkeypatch, tmp_path: Path
) -> None:
    package = station_package(tmp_path / "pkg", recipe=owner_recipe())  # 5 x 16 + top-down
    with zipfile.ZipFile(package) as archive:
        photos = json.loads(archive.read("metadata/photos.json"))["photos"]
    names = [Path(photo["image_path"]).name for photo in photos]
    keys = [f"images/{name}" for name in names]
    rings = [(r, s) for r in range(5) for s in range(16)] + [(5, 0)]
    facts: dict[str, object] = {
        "capture_sequence": {key: n for n, key in enumerate(keys)},
        "station_rings": dict(zip(keys, rings, strict=True)),
        "station_stops_per_ring": 16,
        "station_top_down_ring": 5,
        "station_masks": {key: f"masks/{Path(key).stem}.png" for key in keys},
        "station_package": str(package),
    }
    monkeypatch.setattr(build_model.shutil, "copyfile", lambda s, d: Path(d).write_bytes(b"x"))
    # placeholder photos: the mask size check has its own test below
    monkeypatch.setattr(build_model, "_same_size", lambda mask, photo: None)
    stages, commands = _plan(monkeypatch, tmp_path / "w", "fast", facts)
    stages["feature-extraction"].execute(_context(names))
    extract = commands["feature-extraction"][-1]
    mask_dir = Path(extract[extract.index("--ImageReader.mask_path") + 1])
    images = sorted(path.name for path in (tmp_path / "w/outputs/colmap/images").glob("*"))
    assert sorted(path.name for path in mask_dir.glob("*.png")) == [f"{n}.png" for n in images]
    stages["matching"].execute(_context([]))
    args = commands["matching"][0]
    lines = Path(args[args.index("--match_list_path") + 1]).read_text("utf-8").splitlines()
    assert len(lines) == len(station_fast_pairs(rings, 16, 5))
    assert len(lines) != len(fast_match_pairs(81))  # not the guessed rings of 16
    only_station = {(0, 31), (66, 80)}  # ring-above stop wrap; top-down with ring 4 stop 2
    assert not only_station & set(fast_match_pairs(81))
    for i, j in only_station:
        assert f"{images[i]} {images[j]}" in lines


def test_station_photo_without_a_ring_stops_the_build(monkeypatch, tmp_path: Path) -> None:
    names = [f"0000_e{n}.jpg" for n in range(3)]
    keys = [f"images/{name}" for name in names]
    facts: dict[str, object] = {
        "station_rings": {keys[0]: (0, 0), keys[1]: (0, 1)},  # the third photo has none
        "station_stops_per_ring": 3,
    }
    stages, _ = _plan(monkeypatch, tmp_path, "fast", facts)
    try:
        stages["feature-extraction"].execute(_context(names))
    except BuildModelError as error:
        assert "no ring" in str(error)
    else:
        raise AssertionError("a station photo without a ring must not fall back")


def test_station_refusals_and_question_are_translated() -> None:
    texts = [*build_model.STATION_REFUSALS.values(), "Build a partial station run"]
    assert all(text in i18n.TURKISH for text in texts)
    assert all("{detail}" in i18n.TURKISH[text] for text in build_model.STATION_REFUSALS.values())


def _scene(seed: int) -> np.ndarray:
    """SYNTHETIC station photo: plain backdrop over a plain table, a textured bottle."""
    rng = np.random.default_rng(seed)
    image = np.empty((450, 600, 3), np.uint8)
    image[:150], image[150:] = (214, 219, 219), (140, 133, 128)
    block = rng.integers(20, 235, (30, 10, 3), dtype=np.uint8)
    image[80:380, 250:350] = cv2.resize(block, (100, 300), interpolation=cv2.INTER_NEAREST)
    return image


def _station_inputs(tmp_path: Path, count: int, *, plain: bool = True) -> list[str]:
    folder = tmp_path / "inputs/images"
    folder.mkdir(parents=True)
    names = [f"{n:04d}_e30-s{n:02d}.jpg" for n in range(count)]
    rng = np.random.default_rng(9)
    for n, name in enumerate(names):
        image = _scene(n) if plain else rng.integers(0, 255, (450, 600, 3), dtype=np.uint8)
        (folder / name).write_bytes(cv2.imencode(".jpg", image)[1].tobytes())
    return names


def _station_facts(names: list[str], **more: object) -> dict[str, object]:
    keys = [f"images/{name}" for name in names]
    facts: dict[str, object] = {
        "capture_sequence": {key: n for n, key in enumerate(keys)},
        "station_rings": {key: (0, n) for n, key in enumerate(keys)},
        "station_stops_per_ring": len(keys),
        "station_masks": {},
    }
    facts.update(more)
    return facts


def _real_copy(monkeypatch) -> None:
    monkeypatch.setattr(
        build_model.shutil, "copyfile", lambda s, d: Path(d).write_bytes(Path(s).read_bytes())
    )


def test_photos_without_a_package_mask_get_one_made_from_the_backdrop(
    monkeypatch, tmp_path: Path
) -> None:
    names = _station_inputs(tmp_path, 4)
    stages, commands = _plan(monkeypatch, tmp_path, "fast", _station_facts(names))
    _real_copy(monkeypatch)
    stages["feature-extraction"].execute(_context(names))
    extract = commands["feature-extraction"][-1]
    mask_dir = Path(extract[extract.index("--ImageReader.mask_path") + 1])
    images = sorted(path.name for path in (tmp_path / "outputs/colmap/images").glob("*"))
    assert sorted(path.name for path in mask_dir.glob("*.png")) == [f"{n}.png" for n in images]
    for name in images:
        mask = cv2.imread(str(mask_dir / f"{name}.png"), cv2.IMREAD_UNCHANGED)
        assert mask.ndim == 2 and mask.shape == (450, 600)
        assert mask[230, 300] == 255 and mask[20, 20] == 0 and mask[440, 20] == 0


def test_a_package_mask_of_the_wrong_size_stops_the_build(monkeypatch, tmp_path: Path) -> None:
    names = _station_inputs(tmp_path, 2)
    package = tmp_path / "masks.packscan"
    keys = [f"images/{name}" for name in names]
    with zipfile.ZipFile(package, "w") as archive:
        for key in keys:
            mask = np.zeros((600, 450), np.uint8)  # turned: 450 x 600 photos
            archive.writestr(f"masks/{Path(key).stem}.png", cv2.imencode(".png", mask)[1].tobytes())
    masks = {key: f"masks/{Path(key).stem}.png" for key in keys}
    facts = _station_facts(names, station_masks=masks, station_package=str(package))
    stages, commands = _plan(monkeypatch, tmp_path, "fast", facts)
    _real_copy(monkeypatch)
    try:
        stages["feature-extraction"].execute(_context(names))
    except BuildModelError as error:
        assert error.code == "station_masks_required" and "not the size" in str(error)
    else:
        raise AssertionError("a turned package mask must not reach COLMAP")
    assert "feature-extraction" not in commands


def test_a_photo_whose_mask_cannot_be_made_stops_the_build(monkeypatch, tmp_path: Path) -> None:
    names = _station_inputs(tmp_path, 3, plain=False)
    stages, commands = _plan(monkeypatch, tmp_path, "fast", _station_facts(names))
    _real_copy(monkeypatch)
    try:
        stages["feature-extraction"].execute(_context(names))
    except BuildModelError as error:
        assert error.code == "station_masks_required"
        assert "3 photo(s)" in str(error) and names[0] in str(error)
        assert "no plain backdrop" in str(error)
    else:
        raise AssertionError("a station photo without a mask must not be built unmasked")
    assert "feature-extraction" not in commands  # COLMAP never ran


def _colmap_database(path: Path, names: list[str]) -> None:
    """The two COLMAP 4.2.1 tables the prior writer touches, as the real engine creates them."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as db:
        db.execute(
            "CREATE TABLE images (image_id INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL, "
            "name TEXT NOT NULL UNIQUE, camera_id INTEGER NOT NULL)"
        )
        db.execute(
            "CREATE TABLE pose_priors (pose_prior_id INTEGER PRIMARY KEY NOT NULL, "
            "corr_data_id INTEGER NOT NULL, corr_sensor_id INTEGER NOT NULL, "
            "corr_sensor_type INTEGER NOT NULL, position BLOB, position_covariance BLOB, "
            "gravity BLOB, coordinate_system INTEGER NOT NULL)"
        )
        db.executemany(
            "INSERT INTO images (name, camera_id) VALUES (?, 1)", [(n,) for n in reversed(names)]
        )
    db.close()


def test_position_priors_are_written_as_colmap_stores_them(tmp_path: Path) -> None:
    names = ["0000_a.jpg", "0001_b.jpg", "0002_c.jpg"]
    database = tmp_path / "database.db"
    _colmap_database(database, names)
    centres = [(500.0, 0.0, 180.0), (0.0, 500.0, 180.0), (-1.5, 2.5, 640.0)]
    with sqlite3.connect(database) as db:  # a GPS prior COLMAP read from photo EXIF
        db.execute(
            "INSERT INTO pose_priors VALUES (7, 1, 1, 0, ?, NULL, NULL, 0)",
            (struct.pack("<3d", 36.8, -1.3, 1700.0),),
        )
        nan = struct.pack("<3d", math.nan, math.nan, math.nan)  # EXIF orientation, no GPS
        db.execute("INSERT INTO pose_priors VALUES (8, 2, 1, 0, ?, NULL, NULL, -1)", (nan,))
    db.close()
    assert write_position_priors(database, centres, 20.0) == 2  # GPS + UNDEFINED replaced
    with sqlite3.connect(database) as db:
        rows = db.execute(
            "SELECT i.name, p.corr_sensor_id, p.corr_sensor_type, p.position, "
            "p.position_covariance, p.gravity, p.coordinate_system "
            "FROM pose_priors p JOIN images i ON i.image_id = p.corr_data_id ORDER BY i.name"
        ).fetchall()
    db.close()
    assert [row[0] for row in rows] == names  # by name, not by the reversed image ids
    for (_name, sensor, kind, position, covariance, gravity, system), centre in zip(
        rows, centres, strict=True
    ):
        assert (sensor, kind, system) == (1, 0, 1)  # camera 1, CAMERA, CARTESIAN
        assert struct.unpack("<3d", position) == centre
        assert struct.unpack("<9d", covariance) == (400.0, 0, 0, 0, 400.0, 0, 0, 0, 400.0)
        assert all(math.isnan(v) for v in struct.unpack("<3d", gravity))
    try:
        write_position_priors(database, centres, 20.0)
    except BuildModelError as error:
        assert "already has pose priors" in str(error)
    else:
        raise AssertionError("priors must not be written twice")
    for label, other_names, other_centres in (
        ("count", names, centres[:2]),
        ("order", ["0000_a.jpg", "0002_c.jpg", "0003_d.jpg"], centres),
    ):
        _colmap_database(tmp_path / f"{label}.db", other_names)
        try:
            write_position_priors(tmp_path / f"{label}.db", other_centres, 20.0)
        except BuildModelError as error:
            assert "do not match the photos" in str(error)
        else:
            raise AssertionError(f"a {label} mismatch must be refused")


def test_station_priors_go_to_the_database_and_select_the_pose_prior_mapper(
    monkeypatch, tmp_path: Path
) -> None:
    names = _station_inputs(tmp_path, 3)
    keys = [f"images/{name}" for name in names]
    priors = {key: [100.0 * n, 0.0, 200.0] for n, key in enumerate(keys)}
    facts = _station_facts(names, station_priors=priors)
    stages, _ = _plan(monkeypatch, tmp_path, "fast", facts)
    _real_copy(monkeypatch)
    commands: dict[str, list[tuple[str, ...]]] = {}
    database = tmp_path / "outputs/colmap/database.db"

    def run(stage_id, planned, cancel):
        commands[stage_id] = [tuple(args) for args, _cwd in planned]
        if stage_id == "feature-extraction":
            images = sorted(p.name for p in (tmp_path / "outputs/colmap/images").glob("*"))
            _colmap_database(database, images)
            return ReconstructionStageResult(stage_id, StageStatus.SUCCEEDED, 0, 0.0, "", "")
        return ReconstructionStageResult(stage_id, StageStatus.FAILED, 1, 0.0, "", "")

    monkeypatch.setattr(build_model, "_run_commands", run)
    monkeypatch.setattr(build_model, "canonicalize_image_ids", lambda database: None)
    stages["feature-extraction"].execute(_context(names))
    assert facts["station_priors_written"] is True
    with sqlite3.connect(database) as db:
        stored = [
            struct.unpack("<3d", row[0])
            for row in db.execute(
                "SELECT position FROM pose_priors p JOIN images i ON i.image_id = p.corr_data_id "
                "ORDER BY i.name"
            )
        ]
    db.close()
    assert stored == [tuple(priors[key]) for key in keys]
    stages["sparse-mapping"].execute(_context([]))
    mapper = commands["sparse-mapping"][0]
    assert mapper[1] == "pose_prior_mapper"
    std = f"{STATION_PRIOR_STD_MM:g}"
    for option in ("--prior_position_std_x", "--prior_position_std_y", "--prior_position_std_z"):
        assert mapper[mapper.index(option) + 1] == std
    assert mapper[mapper.index("--use_robust_loss_on_prior_position") + 1] == "1"
    assert mapper[mapper.index("--Mapper.num_threads") + 1] == "1"
    # without priors the plain mapper is kept
    plain = _station_facts(names)
    stages, plain_commands = _plan(monkeypatch, tmp_path / "plain", "fast", plain)
    stages["sparse-mapping"].execute(_context([]))
    assert plain_commands["sparse-mapping"][0][1] == "mapper"


def _camera(path: Path, model_id: int, width: int, height: int, params: list[float]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = struct.pack("<Q", 1) + struct.pack("<iiQQ", 1, model_id, width, height)
    path.write_bytes(data + struct.pack(f"<{len(params)}d", *params))


def test_station_masks_reach_openmvs_densify(monkeypatch, tmp_path: Path) -> None:
    names = _station_inputs(tmp_path, 3)
    facts = _station_facts(names)
    stages, commands = _plan(monkeypatch, tmp_path, "fast", facts)
    _real_copy(monkeypatch)
    stages["feature-extraction"].execute(_context(names))
    out = tmp_path / "outputs"
    images = sorted(path.name for path in (out / "colmap/images").glob("*"))
    facts["sparse_model"] = out / "colmap/sparse/0"
    _camera(out / "colmap/sparse/0/cameras.bin", 4, 600, 450, [480, 480, 300, 225, 0, 0, 0, 0])
    _camera(out / "dense/sparse/cameras.bin", 1, 600, 450, [480, 480, 300, 225])
    (out / "dense/images").mkdir(parents=True)
    for name in images:
        (out / "dense/images" / name).write_bytes(b"x")

    def run(stage_id, planned, cancel):
        commands[stage_id] = [tuple(args) for args, _cwd in planned]
        if stage_id == "openmvs-conversion":
            (out / "mvs/scene.mvs").write_bytes(b"x")
            return ReconstructionStageResult(stage_id, StageStatus.SUCCEEDED, 0, 0.0, "", "")
        return ReconstructionStageResult(stage_id, StageStatus.FAILED, 1, 0.0, "", "")

    monkeypatch.setattr(build_model, "_run_commands", run)
    converted = stages["openmvs-conversion"].execute(_context([]))
    assert "3 station masks undistorted for OpenMVS" in converted.stage_result.stdout
    masks = sorted(path.name for path in (out / "mvs/masks").glob("*"))
    assert masks == sorted(f"{Path(name).stem}.mask.png" for name in images)
    stages["dense-point-cloud"].execute(_context([]))
    densify = commands["dense-point-cloud"][0]
    assert densify[densify.index("--mask-path") + 1] == "masks"  # run in mvs/
    assert densify[densify.index("--ignore-mask-label") + 1] == "0"
    # a mask that cannot be warped stops the build (the record says the build is masked)
    first = sorted((out / "colmap/masks").glob("*.png"))[0]
    first.write_bytes(b"")
    with pytest.raises(build_model.BuildModelError) as stopped:
        stages["openmvs-conversion"].execute(_context([]))
    assert stopped.value.code == "station_masks_required"
    # a build without station masks densifies as before
    plain = tmp_path / "plain"
    plain_names = _station_inputs(plain, 2)
    stages, plain_commands = _plan(monkeypatch, plain, "fast", {"station_rings": {}})
    stages["dense-point-cloud"].execute(_context(plain_names))
    assert "--mask-path" not in plain_commands["dense-point-cloud"][0]
