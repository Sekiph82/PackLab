"""PL-0530: object masks for capture-station photos by keying out a plain backdrop.

A fixed camera and a turning product make the static background match itself across the
whole ring, so a station build needs an object mask per photo. The station is set up with a
plain (matte or backlit) backdrop, so the background is what joins the picture's edge in the
backdrop colour:

1. Each half of each picture side (a band ``EDGE_BAND`` of the short side wide) that is
   near-uniform is a sample of the backdrop or the table: its median colour in CIE Lab and
   the spread round it. A piece that is not uniform (the product, or a cable, runs out of
   the picture there) is not used; fewer than ``MIN_BACKDROP_SIDES`` usable pieces refuses
   the photo.
2. A pixel is backdrop-coloured when it is within ``max(MIN_TOLERANCE, SPREAD_FACTOR x
   spread)`` of a piece's colour. Backdrop-coloured regions that touch the picture edge are
   background; everything else is the object (with the platter, which turns with it).
3. Specks are opened away, parts much smaller than the largest are dropped, holes are
   filled and the mask grows by ``GROW`` of the short side so features on the silhouette
   edge are kept. A result that runs along more than ``MAX_EDGE`` of the picture edge, or
   ``MAX_SIDE`` of any one side (a textured table never keyed out), is refused.

The backdrop must contrast with the product: a white product on a white backdrop is cut
away and cannot be detected here; the station guide asks for a contrasting backdrop.

The mask is 8-bit grayscale, 255 object, 0 background (COLMAP ignores features at 0). It is a
derived first guess: a photo where no object, or no backdrop, is found is refused rather
than guessed. Proven only on synthetic renders, not on the real station's backdrop.
"""

from __future__ import annotations

import struct
from pathlib import Path

import cv2
import numpy as np

METHOD = "station_backdrop_key_v1"
WORK_SIZE = 800  # long side the keying runs at, px
EDGE_BAND = 0.03  # of the short side
UNIFORM_SPREAD = 14.0  # Lab units (90th percentile distance to the side median)
MIN_BACKDROP_SIDES = 2
MIN_TOLERANCE = 10.0
SPREAD_FACTOR = 2.5
KEEP_PART = 0.05  # of the largest object part's area
GROW = 0.01  # of the short side
MIN_OBJECT = 0.005  # of the picture
MAX_OBJECT = 0.85
MAX_EDGE = 0.5  # of the picture's edge pixels the object may run along
MAX_SIDE = 0.9  # of any one side


class StationMaskError(ValueError):
    """No trustworthy mask for this photo; the reason is operator-readable."""


def read_image(path: Path) -> np.ndarray:
    """BGR pixels of a JPEG/PNG/TIFF photo (any path, also non-ASCII on Windows).

    The EXIF orientation tag is ignored: COLMAP 4.2.1 reads the stored pixels unturned, and
    a mask must line up with what COLMAP sees.
    """
    data = np.fromfile(str(path), dtype=np.uint8)
    flags = cv2.IMREAD_COLOR | cv2.IMREAD_IGNORE_ORIENTATION
    image = cv2.imdecode(data, flags) if data.size else None
    if image is None:
        raise StationMaskError("the photo cannot be read")
    return image


def _side_samples(lab: np.ndarray, band: int) -> list[np.ndarray]:
    """The edge band in eight pieces: each side's two halves (backdrop above a table)."""
    h, w = lab.shape[:2]
    pieces = []
    for strip, length in (
        (lab[:band], w),
        (lab[-band:], w),
        (lab[:, :band].transpose(1, 0, 2), h),
        (lab[:, -band:].transpose(1, 0, 2), h),
    ):
        pieces += [strip[:, : length // 2], strip[:, length // 2 :]]
    return [piece.reshape(-1, 3) for piece in pieces]


def backdrop_mask(image: np.ndarray) -> np.ndarray:
    """Object mask (uint8, 0/255, the photo's size) of a BGR station photo."""
    if image.ndim != 3 or image.shape[2] != 3 or min(image.shape[:2]) < 16:
        raise StationMaskError("the photo is too small or not a colour picture")
    height, width = image.shape[:2]
    scale = min(1.0, WORK_SIZE / max(height, width))
    small = (
        cv2.resize(
            image,
            (round(width * scale), round(height * scale)),
            interpolation=cv2.INTER_AREA,
        )
        if scale < 1.0
        else image
    )
    lab = cv2.cvtColor(small, cv2.COLOR_BGR2LAB).astype(np.float32)
    lab[..., 0] *= 100.0 / 255.0  # OpenCV 8-bit Lab: L 0..255, a/b offset by 128
    lab[..., 1:] -= 128.0
    h, w = lab.shape[:2]
    short = min(h, w)
    band = max(2, round(EDGE_BAND * short))
    backdrop = np.zeros((h, w), dtype=bool)
    sides = 0
    for sample in _side_samples(lab, band):
        centre = np.median(sample, axis=0)
        spread = float(np.percentile(np.linalg.norm(sample - centre, axis=1), 90))
        if spread > UNIFORM_SPREAD:
            continue  # the object or something else crosses this side
        sides += 1
        tolerance = max(MIN_TOLERANCE, SPREAD_FACTOR * spread)
        backdrop |= np.linalg.norm(lab - centre, axis=2) <= tolerance
    if sides < MIN_BACKDROP_SIDES:
        raise StationMaskError("no plain backdrop found round the picture edge")
    count, labels = cv2.connectedComponents(backdrop.astype(np.uint8), connectivity=4)
    edge = np.unique(np.concatenate([labels[0], labels[-1], labels[:, 0], labels[:, -1]]))
    background = np.isin(labels, edge[edge > 0])
    obj: np.ndarray = (~background).astype(np.uint8)
    obj = cv2.morphologyEx(obj, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    count, labels, stats, _ = cv2.connectedComponentsWithStats(obj, connectivity=8)
    if count <= 1:
        raise StationMaskError("no object found in front of the backdrop")
    areas = stats[1:, cv2.CC_STAT_AREA]
    keep = 1 + np.flatnonzero(areas >= KEEP_PART * areas.max())
    obj = np.isin(labels, keep).astype(np.uint8)
    # holes: not-object regions that do not reach the picture edge
    count, labels = cv2.connectedComponents(1 - obj, connectivity=4)
    edge = np.unique(np.concatenate([labels[0], labels[-1], labels[:, 0], labels[:, -1]]))
    obj[(labels > 0) & ~np.isin(labels, edge)] = 1
    grow = max(1, round(GROW * short))
    obj = cv2.dilate(obj, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * grow + 1,) * 2))
    share = float(obj.mean())
    if share < MIN_OBJECT:
        raise StationMaskError("no object found in front of the backdrop")
    if share > MAX_OBJECT:
        raise StationMaskError("the object fills the picture; the backdrop was not found")
    edges = [obj[0], obj[-1], obj[:, 0], obj[:, -1]]
    edge_pixels = np.concatenate([obj[0], obj[-1], obj[1:-1, 0], obj[1:-1, -1]])
    if float(edge_pixels.mean()) > MAX_EDGE or max(float(e.mean()) for e in edges) > MAX_SIDE:
        # a textured table or a backdrop the colour of the product: the static scene would
        # be kept as "object" and match itself
        raise StationMaskError("the object runs along most of the picture edge")
    mask: np.ndarray = obj * np.uint8(255)
    if scale < 1.0:
        mask = cv2.resize(mask, (width, height), interpolation=cv2.INTER_LINEAR)
        mask = np.where(mask >= 128, np.uint8(255), np.uint8(0))
    return mask


def write_mask_png(mask: np.ndarray, target: Path) -> bytes:
    """Write ``mask`` as an 8-bit grayscale PNG; returns the bytes written."""
    ok, encoded = cv2.imencode(".png", mask)
    if not ok:
        raise StationMaskError("the mask cannot be encoded")
    data = encoded.tobytes()
    target.write_bytes(data)
    return data


# COLMAP camera model ids (src/colmap/sensor/models.h) and their parameter counts.
_COLMAP_MODELS = {0: ("SIMPLE_PINHOLE", 3), 1: ("PINHOLE", 4), 4: ("OPENCV", 8)}


def read_colmap_cameras(path: Path) -> dict[int, tuple[str, int, int, tuple[float, ...]]]:
    """``cameras.bin`` of a COLMAP model: id -> (model, width, height, params)."""
    data = Path(path).read_bytes()
    try:
        (count,) = struct.unpack_from("<Q", data, 0)
        offset, cameras = 8, {}
        for _ in range(count):
            camera_id, model_id, width, height = struct.unpack_from("<IiQQ", data, offset)
            offset += 24
            if model_id not in _COLMAP_MODELS:
                raise StationMaskError("the camera model cannot be read")
            name, size = _COLMAP_MODELS[model_id]
            params = struct.unpack_from(f"<{size}d", data, offset)
            offset += 8 * size
            cameras[camera_id] = (name, int(width), int(height), tuple(params))
    except struct.error as error:
        raise StationMaskError("the camera model cannot be read") from error
    return cameras


def _matrix(name: str, params: tuple[float, ...]) -> tuple[np.ndarray, np.ndarray]:
    """OpenCV camera matrix and distortion; COLMAP's pixel centres are at +0.5."""
    dist: tuple[float, ...]
    if name == "SIMPLE_PINHOLE":
        fx = fy = params[0]
        cx, cy, dist = params[1], params[2], (0.0, 0.0, 0.0, 0.0)
    elif name == "PINHOLE":
        fx, fy, cx, cy = params
        dist = (0.0, 0.0, 0.0, 0.0)
    else:  # OPENCV: fx, fy, cx, cy, k1, k2, p1, p2 (the same formula as OpenCV's)
        fx, fy, cx, cy = params[:4]
        dist = params[4:8]
    matrix = np.array([[fx, 0.0, cx - 0.5], [0.0, fy, cy - 0.5], [0.0, 0.0, 1.0]])
    return matrix, np.array(dist, dtype=np.float64)


def undistort_masks(
    source_cameras: Path,
    undistorted_cameras: Path,
    mask_dir: Path,
    image_names: list[str],
    out_dir: Path,
) -> int:
    """Warp the masks COLMAP used (``<image>.png``) like its ``image_undistorter`` warped the
    photos, into OpenMVS's ``<image stem>.mask.png`` (0 = ignore, 255 = object; nearest
    neighbour, so no new labels). One camera in both models (``single_camera``); returns the
    count written."""
    before = read_colmap_cameras(source_cameras)
    after = read_colmap_cameras(undistorted_cameras)
    if len(before) != 1 or len(after) != 1:
        raise StationMaskError("the masks need one shared camera")
    name, source_width, source_height, params = next(iter(before.values()))
    new_name, width, height, new_params = next(iter(after.values()))
    if new_name not in {"PINHOLE", "SIMPLE_PINHOLE"}:
        raise StationMaskError("the camera model cannot be read")
    matrix, dist = _matrix(name, params)
    new_matrix, _ = _matrix(new_name, new_params)
    map_x, map_y = cv2.initUndistortRectifyMap(
        matrix, dist, None, new_matrix, (width, height), cv2.CV_32FC1
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    written = 0
    for image in image_names:
        source = mask_dir / f"{image}.png"
        if not source.is_file():
            raise StationMaskError("the mask cannot be read")
        data = np.fromfile(str(source), np.uint8)
        try:
            mask = cv2.imdecode(data, cv2.IMREAD_GRAYSCALE | cv2.IMREAD_IGNORE_ORIENTATION)
        except cv2.error:
            mask = None  # an empty file raises instead of returning None
        if mask is None:
            raise StationMaskError("the mask cannot be read")
        if mask.shape != (source_height, source_width):
            raise StationMaskError("the mask is not the size of its photo")
        warped = cv2.remap(
            mask, map_x, map_y, cv2.INTER_NEAREST, borderMode=cv2.BORDER_CONSTANT, borderValue=0
        )
        write_mask_png(warped, out_dir / f"{Path(image).stem}.mask.png")
        written += 1
    return written


__all__ = [
    "METHOD",
    "StationMaskError",
    "backdrop_mask",
    "read_colmap_cameras",
    "read_image",
    "undistort_masks",
    "write_mask_png",
]
