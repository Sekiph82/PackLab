"""PL-0530: Studio builds of capture-station packages (synthetic FakeCamera runs, fake engines)."""

from __future__ import annotations

import hashlib
import json
import struct
import zipfile
import zlib
from pathlib import Path

from tests.studio.test_build_fast_preset import _context, _plan
from tests.studio.test_build_model import FakeBackend, _import, _pump, _window

from packlab_core.camera_backend import CameraSession, FakeCamera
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
    BuildModelError,
    fast_match_pairs,
    station_fast_pairs,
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


def test_inbox_shows_the_camera_and_refuses_an_unmasked_station_build(
    monkeypatch, tmp_path: Path
) -> None:
    package = station_package(tmp_path / "pkg", masked=False)
    app, window, inbox, _builds = _window(monkeypatch, tmp_path, FakeBackend())
    try:
        _import(inbox, package)
        entry = inbox.session.entries()[0]
        assert entry.device_model == "Canon EOS R6 Mark II" and entry.capture_mode == "station"
        assert window.job_manager.jobs() == ()  # the auto build was refused
        assert "object mask for every photo" in inbox.status_label.text()
        digest = hashlib.sha256(package.read_bytes()).hexdigest()
        try:
            window.build_model.build(package, "station-run", digest, accept_partial=True)
        except BuildModelError as error:
            assert error.code == "station_masks_required"  # no override for masks
        else:
            raise AssertionError("an unmasked station run must not build")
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
