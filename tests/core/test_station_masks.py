"""PL-0530: station object masks by backdrop keying (SYNTHETIC pictures with known silhouettes)."""

from __future__ import annotations

import struct
from pathlib import Path

import cv2
import numpy as np
import pytest

from packlab_core.station_masks import (
    StationMaskError,
    backdrop_mask,
    read_colmap_cameras,
    read_image,
    undistort_masks,
    write_mask_png,
)


def scene(
    width: int = 1200, height: int = 900, *, seed: int = 0, horizon: float = 0.3
) -> tuple[np.ndarray, np.ndarray]:
    """A plain backdrop above a plain table, a textured bottle on a textured platter."""
    rng = np.random.default_rng(seed)
    image = np.empty((height, width, 3), np.float32)
    image[: int(horizon * height)] = (214, 219, 219)  # backdrop (BGR)
    image[int(horizon * height) :] = (140, 133, 128)  # table
    truth = np.zeros((height, width), np.uint8)
    cv2.ellipse(truth, (width // 2, int(0.8 * height)), (width // 3, height // 9), 0, 0, 360, 1, -1)
    cv2.rectangle(
        truth, (int(0.4 * width), int(0.2 * height)), (int(0.6 * width), int(0.8 * height)), 1, -1
    )
    texture = cv2.resize(
        rng.integers(20, 235, (height // 12, width // 12, 3)).astype(np.float32),
        (width, height),
        interpolation=cv2.INTER_NEAREST,
    )
    image[truth > 0] = texture[truth > 0]
    image += rng.normal(0, 1.5, image.shape)
    return np.clip(image, 0, 255).astype(np.uint8), truth > 0


def test_the_mask_covers_the_object_and_drops_backdrop_and_table() -> None:
    image, truth = scene()
    mask = backdrop_mask(image)
    assert mask.shape == truth.shape and mask.dtype == np.uint8
    assert set(np.unique(mask)) <= {0, 255}
    obj = mask > 0
    assert (obj & truth).sum() / truth.sum() > 0.995  # the object is kept
    # nothing beyond the grown edge (1 % of the short side, 9 px) plus resampling slack
    away = cv2.distanceTransform((~truth).astype(np.uint8), cv2.DIST_L2, 5)
    assert away[obj].max() <= 9 + 2
    assert not obj[:20].any() and not obj[-5:, :20].any()  # backdrop and table are background


def test_a_hole_inside_the_object_is_filled_and_the_result_is_reproducible() -> None:
    image, truth = scene(seed=2)
    image[400:440, 560:640] = (214, 219, 219)  # backdrop-coloured patch inside the object
    mask = backdrop_mask(image)
    assert (mask[400:440, 560:640] == 255).all()
    assert np.array_equal(mask, backdrop_mask(image.copy()))


def test_photos_without_a_backdrop_or_an_object_are_refused() -> None:
    rng = np.random.default_rng(1)
    clutter = rng.integers(0, 255, (300, 400, 3)).astype(np.uint8)
    with pytest.raises(StationMaskError, match="no plain backdrop"):
        backdrop_mask(clutter)
    empty, _truth = scene()
    empty[:] = (214, 219, 219)
    with pytest.raises(StationMaskError, match="no object found"):
        backdrop_mask(empty)
    full = np.full((300, 400, 3), (214, 219, 219), np.uint8)
    full[12:-12, 12:-12] = rng.integers(0, 255, (276, 376, 3)).astype(np.uint8)
    with pytest.raises(StationMaskError, match="fills the picture"):
        backdrop_mask(full)
    with pytest.raises(StationMaskError):
        backdrop_mask(np.zeros((8, 8, 3), np.uint8))
    table, _truth = scene(seed=4, horizon=0.5)
    table[300:] = rng.integers(60, 200, (600, 1200, 3)).astype(np.uint8)  # textured table
    table[:300, :] = (214, 219, 219)
    with pytest.raises(StationMaskError, match="along most of the picture edge"):
        backdrop_mask(table)
    low, _truth = scene(seed=5, horizon=0.55)  # textured table in the bottom 45 %
    low[495:] = rng.integers(60, 200, (405, 1200, 3)).astype(np.uint8)
    with pytest.raises(StationMaskError, match="along most of the picture edge"):
        backdrop_mask(low)


def test_masks_are_written_as_8_bit_grayscale_png_and_photos_read_from_any_path(
    tmp_path: Path,
) -> None:
    image, _truth = scene(600, 450)
    folder = tmp_path / "çekim ü"
    folder.mkdir()
    photo = folder / "0001_e10-s01.jpg"
    photo.write_bytes(cv2.imencode(".jpg", image)[1].tobytes())
    mask = backdrop_mask(read_image(photo))
    data = write_mask_png(mask, folder / "0001.png")
    assert data[:8] == b"\x89PNG\r\n\x1a\n" and data[24:26] == bytes([8, 0])  # depth 8, gray
    assert (folder / "0001.png").read_bytes() == data
    # an EXIF orientation tag is not applied: COLMAP sees the stored pixels unturned
    exif = (
        b"Exif\x00\x00II*\x00\x08\x00\x00\x00\x01\x00"
        + b"\x12\x01\x03\x00\x01\x00\x00\x00\x06\x00\x00\x00"
        + b"\x00\x00\x00\x00"
    )
    jpeg = cv2.imencode(".jpg", image)[1].tobytes()
    turned = folder / "turned.jpg"
    turned.write_bytes(
        jpeg[:2] + b"\xff\xe1" + (len(exif) + 2).to_bytes(2, "big") + exif + jpeg[2:]
    )
    default = cv2.imdecode(np.frombuffer(turned.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
    assert default.shape[:2] == (600, 450)  # OpenCV's default turns it
    assert read_image(turned).shape[:2] == (450, 600)
    assert backdrop_mask(read_image(turned)).shape == (450, 600)
    (folder / "bad.jpg").write_bytes(b"not a picture")
    with pytest.raises(StationMaskError, match="cannot be read"):
        read_image(folder / "bad.jpg")


def _cameras_bin(path: Path, model_id: int, width: int, height: int, params: list[float]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = struct.pack("<Q", 1) + struct.pack("<iiQQ", 1, model_id, width, height)
    path.write_bytes(data + struct.pack(f"<{len(params)}d", *params))


def test_masks_follow_the_photos_through_undistortion_as_openmvs_masks(tmp_path: Path) -> None:
    truth = np.zeros((400, 600), np.uint8)
    cv2.circle(truth, (300, 200), 120, 255, -1)
    (tmp_path / "colmap").mkdir()
    write_mask_png(truth, tmp_path / "colmap/0000_a.jpg.png")
    # no distortion and the same camera: the mask is unchanged
    _cameras_bin(tmp_path / "s/cameras.bin", 4, 600, 400, [500, 500, 300, 200, 0, 0, 0, 0])
    _cameras_bin(tmp_path / "d/cameras.bin", 1, 600, 400, [500, 500, 300, 200])
    count = undistort_masks(
        tmp_path / "s/cameras.bin",
        tmp_path / "d/cameras.bin",
        tmp_path / "colmap",
        ["0000_a.jpg"],
        tmp_path / "mvs",
    )
    out = cv2.imread(str(tmp_path / "mvs/0000_a.mask.png"), cv2.IMREAD_UNCHANGED)
    assert count == 1 and out.ndim == 2 and np.array_equal(out, truth)
    # barrel distortion, half-size output: same labels only, circle still centred
    assert read_colmap_cameras(tmp_path / "s/cameras.bin")[1][0] == "OPENCV"
    _cameras_bin(tmp_path / "s/cameras.bin", 4, 600, 400, [500, 500, 300, 200, -0.2, 0, 0, 0])
    _cameras_bin(tmp_path / "d/cameras.bin", 1, 300, 200, [250, 250, 150, 100])
    undistort_masks(
        tmp_path / "s/cameras.bin",
        tmp_path / "d/cameras.bin",
        tmp_path / "colmap",
        ["0000_a.jpg"],
        tmp_path / "mvs",
    )
    out = cv2.imread(str(tmp_path / "mvs/0000_a.mask.png"), cv2.IMREAD_UNCHANGED)
    assert out.shape == (200, 300) and set(np.unique(out)) == {0, 255}
    assert out[100, 150] == 255 and out[5, 5] == 0
    # barrel distortion pulls the edge in: undistorted the circle grows
    assert np.count_nonzero(out) > np.count_nonzero(truth) / 4


def test_unreadable_cameras_or_masks_are_refused(tmp_path: Path) -> None:
    (tmp_path / "bad.bin").write_bytes(b"\x01\x00")
    with pytest.raises(StationMaskError):
        read_colmap_cameras(tmp_path / "bad.bin")
    _cameras_bin(tmp_path / "s/cameras.bin", 2, 600, 400, [500, 300, 200, 0.1])  # SIMPLE_RADIAL
    with pytest.raises(StationMaskError):
        read_colmap_cameras(tmp_path / "s/cameras.bin")
    _cameras_bin(tmp_path / "s/cameras.bin", 0, 600, 400, [500, 300, 200])
    _cameras_bin(tmp_path / "d/cameras.bin", 0, 600, 400, [500, 300, 200])
    with pytest.raises(StationMaskError):
        undistort_masks(
            tmp_path / "s/cameras.bin", tmp_path / "d/cameras.bin", tmp_path, ["x.jpg"], tmp_path
        )


def _colmap_to_source(
    x: float, y: float, new: list[float], old: list[float]
) -> tuple[float, float]:
    """Hand-written COLMAP mapping (OPENCV model): output pixel index -> source pixel index."""
    fx, fy, cx, cy = new
    u, v = (x + 0.5 - cx) / fx, (y + 0.5 - cy) / fy  # pixel centres at +0.5
    ofx, ofy, ocx, ocy, k1, k2, p1, p2 = old
    r2 = u * u + v * v
    radial = k1 * r2 + k2 * r2 * r2
    du = u * radial + 2 * p1 * u * v + p2 * (r2 + 2 * u * u)
    dv = v * radial + 2 * p2 * u * v + p1 * (r2 + 2 * v * v)
    return ofx * (u + du) + ocx - 0.5, ofy * (v + dv) + ocy - 0.5


def test_the_warp_follows_colmaps_camera_model_pixel_by_pixel(tmp_path: Path) -> None:
    rng = np.random.default_rng(5)
    truth = (rng.random((40, 60)) > 0.5).astype(np.uint8) * 255
    truth = cv2.resize(truth, (600, 400), interpolation=cv2.INTER_NEAREST)  # 10 px blocks
    write_mask_png(truth, tmp_path / "a.jpg.png")
    old = [520.0, 505.0, 296.0, 207.0, -0.21, 0.04, 0.002, -0.003]
    new = [200.0, 200.0, 130.0, 85.0]  # 2.6x smaller: a missing +0.5 moves ~0.8 px
    _cameras_bin(tmp_path / "s/cameras.bin", 4, 600, 400, old)
    _cameras_bin(tmp_path / "d/cameras.bin", 1, 260, 170, new)
    undistort_masks(
        tmp_path / "s/cameras.bin", tmp_path / "d/cameras.bin", tmp_path, ["a.jpg"], tmp_path
    )
    out = cv2.imread(str(tmp_path / "a.mask.png"), cv2.IMREAD_UNCHANGED)
    assert out.shape == (170, 260)
    checked = 0
    for y, x in zip(rng.integers(0, 170, 3000), rng.integers(0, 260, 3000), strict=True):
        sx, sy = _colmap_to_source(float(x), float(y), new, old)
        if not (1 <= sx < 598 and 1 <= sy < 398):
            continue
        # away from a block edge the nearest source pixel decides the label
        if abs(sx - round(sx / 10) * 10 + 0.5) < 0.5 or abs(sy - round(sy / 10) * 10 + 0.5) < 0.5:
            continue
        assert out[y, x] == truth[int(round(sy)), int(round(sx))], (x, y, sx, sy)
        checked += 1
    assert checked > 1000


def test_a_mask_of_another_size_or_an_empty_file_is_refused(tmp_path: Path) -> None:
    _cameras_bin(tmp_path / "s/cameras.bin", 4, 600, 400, [500, 500, 300, 200, 0, 0, 0, 0])
    _cameras_bin(tmp_path / "d/cameras.bin", 1, 600, 400, [500, 500, 300, 200])
    write_mask_png(np.zeros((300, 600), np.uint8), tmp_path / "a.jpg.png")
    (tmp_path / "b.jpg.png").write_bytes(b"")
    for name in ("a.jpg", "b.jpg"):
        with pytest.raises(StationMaskError):
            undistort_masks(
                tmp_path / "s/cameras.bin", tmp_path / "d/cameras.bin", tmp_path, [name], tmp_path
            )
