"""PL-0530: Mask Correction saves station masks into the project and the build uses them.

SYNTHETIC photos and masks only; no real station, backdrop or camera evidence.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import cv2
import numpy as np
import pytest
from PySide6.QtCore import QPoint
from tests.studio.test_build_fast_preset import _context, _plan
from tests.studio.test_build_model import FakeBackend, _import, _pump, _window
from tests.studio.test_build_station import _real_copy, _station_facts, _station_inputs
from tests.studio.test_build_station import station_package as make_station_package

from packlab_core.station_mask_corrections import (
    corrections_dir,
    load_corrections,
    save_correction,
)
from packlab_studio import build_model, i18n, station_mask_editor
from packlab_studio.build_model import BuildModelError
from packlab_studio.mask_correction import MaskCorrectionView
from packlab_studio.navigation import Route

WHEN = "2026-12-16T10:00:00+00:00"


def _object_mask() -> np.ndarray:
    mask = np.zeros((450, 600), np.uint8)
    mask[60:400, 220:380] = 255
    return mask


def test_corrected_masks_come_first_and_a_changed_one_stops_the_build(
    monkeypatch, tmp_path: Path
) -> None:
    names = _station_inputs(tmp_path, 3, plain=False)  # no mask can be made for these
    keys = [f"images/{name}" for name in names]
    folder = corrections_dir(tmp_path / "derived", "c" * 64)
    corrected = {}
    for key in keys:
        saved = save_correction(
            folder,
            image_path=key,
            mask=_object_mask(),
            base="blank",
            base_sha256=None,
            editor_id="studio-operator",
            created_at=WHEN,
        )
        corrected[key] = (str(folder / saved.mask_file), saved.mask_sha256)
    facts = _station_facts(names, station_corrected_masks=corrected)
    stages, commands = _plan(monkeypatch, tmp_path, "fast", facts)
    _real_copy(monkeypatch)
    result = stages["feature-extraction"].execute(_context(names))
    assert "3 corrected by the operator" in result.stage_result.stdout
    assert "0 from the package, 0 made" in result.stage_result.stdout
    assert facts["station_unmaskable"] == []
    mask_dir = tmp_path / "outputs/colmap/masks"
    for path in sorted(mask_dir.glob("*.png")):
        assert np.array_equal(cv2.imread(str(path), cv2.IMREAD_UNCHANGED), _object_mask())
    # a correction file edited after saving is never used
    Path(corrected[keys[1]][0]).write_bytes(cv2.imencode(".png", 255 - _object_mask())[1])
    with pytest.raises(BuildModelError) as stopped:
        stages["feature-extraction"].execute(_context(names))
    assert stopped.value.code == "station_masks_required"
    assert "changed since it was saved" in str(stopped.value)
    assert facts["station_unmaskable"] == [keys[1]]


def test_the_photos_without_a_mask_are_named_for_mask_correction(
    monkeypatch, tmp_path: Path
) -> None:
    names = _station_inputs(tmp_path, 2, plain=False)
    facts = _station_facts(names)
    stages, _commands = _plan(monkeypatch, tmp_path, "fast", facts)
    _real_copy(monkeypatch)
    with pytest.raises(BuildModelError):
        stages["feature-extraction"].execute(_context(names))
    assert facts["station_unmaskable"] == [f"images/{name}" for name in names]


def test_masks_are_corrected_in_the_window_and_the_next_build_uses_them(
    monkeypatch, tmp_path: Path
) -> None:
    package = make_station_package(tmp_path / "pkg", masked=False)
    digest = hashlib.sha256(package.read_bytes()).hexdigest()
    app, window, inbox, builds = _window(monkeypatch, tmp_path, FakeBackend())
    work = window.build_model._work
    seen: list[dict] = []

    def spy(*args):
        corrections = dict(window.build_model._station_corrections.get(args[0], {}))
        seen.append({"recorded": args[-1], "corrections": corrections})
        work(*args)

    window.build_model._work = spy  # type: ignore[method-assign]
    try:
        _import(inbox, package)
        _pump(app, lambda: builds.result is not None)
        assert seen[0]["corrections"] == {}
        assert "station_mask_corrections" not in seen[0]["recorded"]
        assert builds.masks_button.isVisibleTo(builds)  # a station build
        builds.masks_button.click()
        page = window.route_stack.views[Route.MASK_CORRECTION]
        assert isinstance(page, MaskCorrectionView)
        assert window.navigation.current_route is Route.MASK_CORRECTION
        assert page.station.isVisibleTo(page) and not page.pixel_page.isVisibleTo(page)
        editor = page.station
        assert editor.photos.count() == 13
        assert editor.photos.currentRow() == 0 and not editor.save_button.isEnabled()
        first = str(editor.photos.currentItem().data(station_mask_editor._ROLE))
        editor.mode.setCurrentIndex(0)  # paint object
        editor.brush_size.setValue(40)
        before = editor._mask.copy()
        editor._begin_stroke()
        editor._stroke(QPoint(5, 5), QPoint(30, 20))
        assert int((editor._mask != before).sum()) > 0 and editor.save_button.isEnabled()
        editor.undo()
        assert np.array_equal(editor._mask, before)
        editor._begin_stroke()
        editor._stroke(QPoint(5, 5), QPoint(30, 20))
        editor.now = lambda: WHEN
        assert editor.save() is True
        layout = window.project_manager.layout
        folder = corrections_dir(layout.path("derived"), digest)
        saved = load_corrections(folder)
        assert list(saved) == [first] and saved[first].created_at == WHEN
        assert "corrected" in editor.photos.item(0).text()
        assert editor.remove_button.isEnabled()
        # switching photo with unsaved strokes asks first; a no keeps the photo
        editor._begin_stroke()
        editor._stroke(QPoint(50, 50), QPoint(60, 60))
        asked: list[str] = []
        editor.confirm_discard = lambda text: asked.append(text) or False
        editor.photos.setCurrentRow(1)
        assert asked and editor.photos.currentRow() == 0
        editor.confirm_discard = lambda text: True
        editor.photos.setCurrentRow(1)
        assert editor.photos.currentRow() == 1 and not editor.dirty
        # Build again: the correction reaches the build and its record
        editor.build_button.click()
        _pump(app, lambda: len(seen) == 2 and builds.result is not None)
        _pump(app, lambda: not window.job_manager.active_jobs())
        assert list(seen[1]["corrections"]) == [first]
        assert seen[1]["recorded"]["station_mask_corrections"] == 1
        assert seen[1]["recorded"]["station_masks_to_make"] == 12  # 13 photos, 1 corrected
        assert seen[1]["recorded"]["station_masks_from_package"] == 0
        assert len(str(seen[1]["recorded"]["station_mask_corrections_sha256"])) == 64
        # a correction changed outside PackLab stops the next build before it starts
        (folder / saved[first].mask_file).write_bytes(b"not the saved mask")
        assert window.start_build("station-run", digest, navigate=False) is None
        assert "changed since it was saved" in inbox.status_label.text()
        page.close_station()
        assert page.pixel_page.isVisibleTo(page) and not page.station.isVisibleTo(page)
    finally:
        window.close()
        app.processEvents()


def test_station_mask_texts_are_translated() -> None:
    texts = [
        "Correct station masks",
        "Station masks of scan {scan}: red is ignored by the build.",
        "Showing {origin}. Paint the object, erase the rest, then Save mask.",
        "Saved. The next build of this scan uses this mask for {photo}.",
        "the corrected masks ({error})",
        "the corrected mask changed since it was saved",
        "the corrected mask has no object left",
        "No mask could be made ({error}); paint the object.",
        "Paint object",
        "Save mask",
        "Use automatic mask",
        "Build again",
    ]
    assert all(text in i18n.TURKISH for text in texts)
    assert "{origin}" in i18n.TURKISH[texts[2]] and "{photo}" in i18n.TURKISH[texts[3]]
    assert build_model.STATION_MASKS.startswith("object masks corrected on the Mask Correction")


def test_a_correction_beats_the_package_mask_and_must_be_the_photo_size(
    monkeypatch, tmp_path: Path
) -> None:
    import zipfile

    names = _station_inputs(tmp_path, 2)
    keys = [f"images/{name}" for name in names]
    package = tmp_path / "masks.packscan"
    with zipfile.ZipFile(package, "w") as archive:
        for key in keys:
            full = np.full((450, 600), 255, np.uint8)
            archive.writestr(f"masks/{Path(key).stem}.png", cv2.imencode(".png", full)[1].tobytes())
    folder = corrections_dir(tmp_path / "derived", "d" * 64)
    saved = save_correction(
        folder,
        image_path=keys[0],
        mask=_object_mask(),
        base="package",
        base_sha256=None,
        editor_id="studio-operator",
        created_at=WHEN,
    )
    corrected = {keys[0]: (str(folder / saved.mask_file), saved.mask_sha256)}
    masks = {key: f"masks/{Path(key).stem}.png" for key in keys}
    facts = _station_facts(
        names,
        station_masks=masks,
        station_package=str(package),
        station_corrected_masks=corrected,
    )
    stages, _commands = _plan(monkeypatch, tmp_path, "fast", facts)
    _real_copy(monkeypatch)
    result = stages["feature-extraction"].execute(_context(names))
    assert "1 corrected by the operator" in result.stage_result.stdout
    assert "1 from the package, 0 made" in result.stage_result.stdout
    written = sorted((tmp_path / "outputs/colmap/masks").glob("*.png"))
    assert len(written) == 2
    assert np.array_equal(cv2.imread(str(written[0]), cv2.IMREAD_UNCHANGED), _object_mask())
    assert cv2.imread(str(written[1]), cv2.IMREAD_UNCHANGED).min() == 255  # the package's
    # a correction of another size never reaches COLMAP
    small = save_correction(
        folder,
        image_path=keys[0],
        mask=_object_mask()[:300, :400],
        base="package",
        base_sha256=None,
        editor_id="studio-operator",
        created_at=WHEN,
    )
    facts["station_corrected_masks"] = {keys[0]: (str(folder / small.mask_file), small.mask_sha256)}
    with pytest.raises(BuildModelError) as stopped:
        stages["feature-extraction"].execute(_context(names))
    assert "not the size" in str(stopped.value) and facts["station_unmaskable"] == [keys[0]]


def test_the_canvas_maps_widget_points_to_photo_pixels(monkeypatch) -> None:
    from packlab_studio.app import create_application

    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    create_application(["packlab-canvas-test"])
    canvas = station_mask_editor.StationMaskCanvas()
    canvas.resize(400, 400)
    canvas.set_photo(np.zeros((100, 200, 3), np.uint8))  # shown 400 x 200, 100 px down
    assert canvas.to_photo(QPoint(0, 100)) == QPoint(0, 0)
    assert canvas.to_photo(QPoint(399, 299)) == QPoint(199, 99)
    assert canvas.to_photo(QPoint(200, 150)) == QPoint(100, 25)
    assert canvas.to_photo(QPoint(200, 50)) is None  # above the photo


def test_a_damaged_correction_is_fixed_in_the_editor_and_unsaved_strokes_are_kept(
    monkeypatch, tmp_path: Path
) -> None:
    package = make_station_package(tmp_path / "pkg", masked=False)
    digest = hashlib.sha256(package.read_bytes()).hexdigest()
    app, window, inbox, builds = _window(monkeypatch, tmp_path, FakeBackend())
    try:
        _import(inbox, package)
        _pump(app, lambda: builds.result is not None)
        _pump(app, lambda: not window.job_manager.active_jobs())
        layout = window.project_manager.layout
        folder = corrections_dir(layout.path("derived"), digest)
        # a correction for a photo that is not in the run: the build refuses at start and
        # the operator lands on Mask Correction
        save_correction(
            folder,
            image_path="images/not-in-run.png",
            mask=_object_mask(),
            base="blank",
            base_sha256=None,
            editor_id="studio-operator",
            created_at=WHEN,
        )
        assert window.start_build("station-run", digest) is None
        assert "is not a photo of this run" in inbox.status_label.text()
        assert window.navigation.current_route is Route.MASK_CORRECTION
        page = window.route_stack.views[Route.MASK_CORRECTION]
        editor = page.station
        assert page.station.isVisibleTo(page)
        # the stray entry is shown and cleared here, after a yes
        assert "not a photo of this run" in editor.status.text()
        assert editor.remove_button.isEnabled()
        resets: list[str] = []
        editor.confirm_discard = lambda text: resets.append(text) or False
        editor.remove()
        assert load_corrections(folder) and len(resets) == 1  # a no keeps everything
        editor.confirm_discard = lambda text: True
        editor.remove()
        assert load_corrections(folder) == {}
        first = str(editor.photos.item(0).data(station_mask_editor._ROLE))
        saved = save_correction(
            folder,
            image_path=first,
            mask=np.full((72, 96), 255, np.uint8),
            base="made",
            base_sha256=None,
            editor_id="studio-operator",
            created_at=WHEN,
        )
        (folder / saved.mask_file).write_bytes(b"edited elsewhere")
        editor.photos.setCurrentRow(1)
        editor.photos.setCurrentRow(0)  # the damaged correction still opens the photo
        assert editor._mask is not None and "cannot be used" in editor.status.text()
        assert editor.remove_button.isEnabled()
        editor.remove()
        assert first not in load_corrections(folder)
        # a damaged manifest: the photos open, Use automatic mask clears everything
        (folder / "corrections.json").write_text("{broken", "utf-8")
        editor.photos.setCurrentRow(1)
        assert editor._mask is not None and "cannot be read" in editor.status.text()
        editor.remove()
        assert load_corrections(folder) == {} and not list(folder.glob("*.png"))
        # unsaved strokes: Build again and reopening ask first
        editor._begin_stroke()
        editor._stroke(QPoint(5, 5), QPoint(20, 20))
        asked: list[str] = []
        editor.confirm_discard = lambda text: asked.append(text) or False
        jobs = len(window.job_manager.jobs())
        editor.build_button.click()
        editor.open_scan(package, "station-run", digest, layout.path("derived"))
        assert len(asked) == 2 and editor.dirty and len(window.job_manager.jobs()) == jobs
    finally:
        window.close()
        app.processEvents()
