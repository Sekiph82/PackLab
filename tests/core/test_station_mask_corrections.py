"""PL-0530: operator-corrected station masks saved in the project (SYNTHETIC masks)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import cv2
import numpy as np
import pytest

from packlab_core.station_mask_corrections import (
    MANIFEST,
    SCHEMA,
    brush,
    corrections_dir,
    load_corrections,
    manifest_sha256,
    read_corrected_mask,
    remove_correction,
    save_correction,
)
from packlab_core.station_masks import StationMaskError

DIGEST = "a" * 64
WHEN = "2026-12-16T10:00:00+00:00"


def _mask() -> np.ndarray:
    mask = np.zeros((90, 120), np.uint8)
    mask[20:70, 40:80] = 255
    return mask


def _save(folder: Path, image: str = "images/s01.jpg", **more: object):
    arguments: dict[str, object] = {
        "image_path": image,
        "mask": _mask(),
        "base": "made",
        "base_sha256": "b" * 64,
        "editor_id": "studio-operator",
        "created_at": WHEN,
    }
    arguments.update(more)
    return save_correction(folder, **arguments)  # type: ignore[arg-type]


def test_a_saved_correction_is_read_back_with_its_digest(tmp_path: Path) -> None:
    folder = corrections_dir(tmp_path / "derived", DIGEST)
    assert folder == tmp_path / "derived" / "station-masks" / DIGEST
    assert load_corrections(folder) == {} and manifest_sha256(folder) is None
    saved = _save(folder, mask=np.where(_mask() > 0, 200, 3).astype(np.uint8))
    assert saved.mask_file == "s01.png" and (saved.width, saved.height) == (120, 90)
    data = read_corrected_mask(folder, saved)
    assert hashlib.sha256(data).hexdigest() == saved.mask_sha256
    decoded = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_UNCHANGED)
    assert decoded.ndim == 2 and set(np.unique(decoded)) == {0, 255}  # binarised at 128
    manifest = json.loads((folder / MANIFEST).read_text("utf-8"))
    assert manifest["schema"] == SCHEMA and manifest["masks"][0]["base"] == "made"
    assert load_corrections(folder) == {"images/s01.jpg": saved}
    again = _save(folder, base="package", base_sha256=None)  # replaces, one entry per photo
    assert list(load_corrections(folder).values()) == [again]
    assert [p.name for p in folder.iterdir() if p.name.endswith(".tmp")] == []


def test_a_changed_or_missing_mask_file_is_refused(tmp_path: Path) -> None:
    folder = corrections_dir(tmp_path, DIGEST)
    saved = _save(folder)
    (folder / saved.mask_file).write_bytes(cv2.imencode(".png", 255 - _mask())[1].tobytes())
    with pytest.raises(StationMaskError, match="changed since it was saved"):
        read_corrected_mask(folder, saved)
    (folder / saved.mask_file).unlink()
    with pytest.raises(StationMaskError, match="missing"):
        read_corrected_mask(folder, saved)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"image_path": "../s01.jpg"}, "not a package photo"),
        ({"image_path": "images/a/b.jpg"}, "not a package photo"),
        ({"base": "guess"}, "unknown mask origin"),
        ({"base_sha256": "xyz"}, "digest is invalid"),
        ({"mask": np.zeros((90, 120), np.uint8)}, "no object left"),
        ({"mask": np.zeros((90, 120, 3), np.uint8)}, "one 8-bit channel"),
        ({"editor_id": "two words"}, "editor_id"),
        ({"created_at": "2026-12-16T10:00:00"}, "timezone"),
    ],
)
def test_bad_corrections_are_refused_and_nothing_is_written(
    tmp_path: Path, change: dict[str, object], message: str
) -> None:
    folder = corrections_dir(tmp_path, DIGEST)
    with pytest.raises(ValueError, match=message):
        _save(folder, **change)
    assert not (folder / MANIFEST).exists()


def test_a_damaged_manifest_is_refused(tmp_path: Path) -> None:
    folder = corrections_dir(tmp_path, DIGEST)
    saved = _save(folder)
    with pytest.raises(StationMaskError, match="scan digest"):
        corrections_dir(tmp_path, "../x")
    body = json.loads((folder / MANIFEST).read_text("utf-8"))
    body["masks"][0]["mask_file"] = "other.png"
    (folder / MANIFEST).write_text(json.dumps(body), "utf-8")
    with pytest.raises(StationMaskError, match="cannot be read"):
        load_corrections(folder)
    body["masks"] = [dict(body["masks"][0], mask_file=saved.mask_file)] * 2  # duplicate photo
    (folder / MANIFEST).write_text(json.dumps(body), "utf-8")
    with pytest.raises(StationMaskError, match="cannot be read"):
        load_corrections(folder)
    (folder / MANIFEST).write_text('{"schema": "other", "masks": []}', "utf-8")
    with pytest.raises(StationMaskError, match="cannot be read"):
        load_corrections(folder)


def test_removing_a_correction_drops_its_file_and_entry(tmp_path: Path) -> None:
    folder = corrections_dir(tmp_path, DIGEST)
    first = _save(folder)
    _save(folder, image="images/s02.jpg")
    assert remove_correction(folder, "images/s01.jpg") is True
    assert not (folder / first.mask_file).exists()
    assert list(load_corrections(folder)) == ["images/s02.jpg"]
    assert remove_correction(folder, "images/s01.jpg") is False


def test_the_brush_paints_and_erases_a_round_stroke() -> None:
    mask = np.zeros((50, 80), np.uint8)
    brush(mask, (10, 25), (60, 25), 4, True)
    assert mask[25, 10] == mask[25, 60] == mask[21, 35] == 255
    assert mask[19, 35] == 0 and mask[25, 70] == 0
    brush(mask, (35, 25), (35, 25), 3, False)
    assert mask[25, 35] == 0 and mask[25, 20] == 255
    with pytest.raises(StationMaskError):
        brush(mask, (0, 0), (1, 1), 0, True)
