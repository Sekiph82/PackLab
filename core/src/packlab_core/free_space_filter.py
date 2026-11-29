"""Free-space filter for dense MVS clouds: drop points the cameras saw straight through.

OpenMVS fuses mixed pixels at an object's silhouette (background mat or glare blended with
the wall) into points that float a few millimetres outside the real surface. Such a point
is "seen" by the few grazing views that produced it, while most other cameras look
through its position and measure something farther away. Each kept per-view depth map
(``depthNNNN.dmap``) therefore votes on every point:

* ``through`` - the point projects into the view and the depth map (minimum over the
  3 x 3 pixels around it, so a one-pixel silhouette misregistration does not count) is
  farther than the point by more than ``tolerance``: the camera saw past it;
* ``agree``   - the depth at that pixel matches the point within ``tolerance``.

A point is dropped when at least ``MIN_THROUGH`` views saw through it and those are not
clearly outnumbered by agreeing views. Pixels without depth cast no vote.

Limits, stated plainly:

* Carving only ever removes the outermost layer, so any bias is toward a slightly smaller
  part. On the two real captures the thresholds were set on (PL-0483, METRIC_UNVERIFIED,
  no caliper truth) 93-100 % of points more than 3 mm outside the wall and 78-91 % of
  those 1.5-3 mm outside go, with about 0.5 % of object points thinned on the surface and
  the 99.5th-percentile height about 0.4 mm lower (end-face points near the tolerance).
* A surface that many depth maps look *through* to the background (clear PET resolved as
  background, a thin fin missing from half the maps) would be carved away. As a coarse
  guard the filter refuses to act - the cloud is returned as built - when it would remove
  more than ``MAX_REMOVED_SHARE`` of all points or has fewer than ``MIN_VIEWS`` depth
  maps. The share is taken over the whole cloud (mat included), so it catches a part being
  eaten wholesale, not a small feature: a thin fin that is a fraction of a percent of the
  cloud and is missing from half the depth maps would still go.
"""

from __future__ import annotations

import struct
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

import numpy as np

METHOD = "openmvs_dmap_free_space_vote_v1"
TOLERANCE = 0.004  # relative depth; about 1.2 mm at a 300 mm camera distance
MIN_THROUGH = 4
THROUGH_PER_AGREE = 0.8
MIN_VIEWS = 12  # fewer depth maps: too little evidence to carve
MAX_REMOVED_SHARE = 0.03  # real captures remove 0.4-0.6 %; more means it is eating surface
_DMAP_MAGIC = 0x5244  # "DR"
_HAS_DEPTH = 1


class FreeSpaceFilterError(ValueError):
    """A depth map could not be read."""


@dataclass(frozen=True, slots=True)
class DepthMap:
    """One OpenMVS depth map with its own pinhole camera (x = K R (X - C))."""

    intrinsics: np.ndarray  # 3x3, already scaled to the depth map's resolution
    rotation: np.ndarray  # 3x3 world -> camera
    center: np.ndarray  # camera centre in world units
    depth: np.ndarray  # (height, width) float32, 0 where unknown
    image: str = ""  # the photo's file name as OpenMVS stored it (may hold a folder)


def read_dmap(path: Path) -> DepthMap:
    """Read an OpenMVS ``.dmap`` (header, K, R, C, depth); normals/confidence are skipped."""

    data = Path(path).read_bytes()
    try:
        magic, kind = struct.unpack_from("<HB", data, 0)
        if magic != _DMAP_MAGIC or not kind & _HAS_DEPTH:
            raise FreeSpaceFilterError(f"{Path(path).name}: not an OpenMVS depth map")
        image_w, image_h, width, height = struct.unpack_from("<4I", data, 4)
        offset = 4 + 16 + 8  # sizes, then depth range (2 x float32)
        (name_size,) = struct.unpack_from("<H", data, offset)
        image = data[offset + 2 : offset + 2 + name_size].decode("utf-8", "replace")
        offset += 2 + name_size
        (neighbours,) = struct.unpack_from("<I", data, offset)
        offset += 4 + 4 * neighbours
        intrinsics = np.frombuffer(data, "<f8", 9, offset).reshape(3, 3).copy()
        rotation = np.frombuffer(data, "<f8", 9, offset + 72).reshape(3, 3).copy()
        center = np.frombuffer(data, "<f8", 3, offset + 144).copy()
        # Copy: a view would pin the whole file (normals and confidence too) in memory.
        depth = (
            np.frombuffer(data, "<f4", width * height, offset + 168).reshape(height, width).copy()
        )
    except (struct.error, ValueError) as error:
        raise FreeSpaceFilterError(f"{Path(path).name}: truncated depth map") from error
    if not (width and height and image_w and image_h):
        raise FreeSpaceFilterError(f"{Path(path).name}: empty depth map")
    intrinsics[0] *= width / image_w
    intrinsics[1] *= height / image_h
    return DepthMap(intrinsics, rotation, center, depth, image)


def write_dmap(path: Path, view: DepthMap, image_size: tuple[int, int] | None = None) -> None:
    """Write a depth-only ``.dmap`` (tests and tools); ``image_size`` is (width, height)."""

    height, width = view.depth.shape
    image_w, image_h = image_size or (width, height)
    intrinsics = view.intrinsics.astype(np.float64).copy()
    intrinsics[0] *= image_w / width
    intrinsics[1] *= image_h / height
    valid = view.depth[view.depth > 0]
    low, high = (float(valid.min()), float(valid.max())) if len(valid) else (0.0, 0.0)
    name = view.image.encode("utf-8")
    Path(path).write_bytes(
        struct.pack("<HBB", _DMAP_MAGIC, _HAS_DEPTH, 0)
        + struct.pack("<4I", image_w, image_h, width, height)
        + struct.pack("<2f", low, high)
        + struct.pack("<H", len(name))
        + name
        + struct.pack("<I", 0)
        + intrinsics.tobytes()
        + view.rotation.astype("<f8").tobytes()
        + view.center.astype("<f8").tobytes()
        + view.depth.astype("<f4").tobytes()
    )


def _eroded(depth: np.ndarray) -> np.ndarray:
    """Minimum over each 3 x 3 neighbourhood; unknown (0) wins, so it never votes."""

    padded = np.pad(depth, 1, mode="edge")
    height, width = depth.shape
    out = depth.copy()
    for dy in range(3):
        for dx in range(3):
            np.minimum(out, padded[dy : dy + height, dx : dx + width], out=out)
    return out


def free_space_votes(
    points: np.ndarray, views: Iterable[DepthMap], tolerance: float = TOLERANCE
) -> tuple[np.ndarray, np.ndarray]:
    """Per point: how many views saw through it, and how many agree with it."""

    points = np.asarray(points, dtype=np.float64)
    finite = np.isfinite(points).all(axis=1)
    points = np.where(finite[:, None], points, 0.0)  # non-finite rows never vote
    through = np.zeros(len(points), dtype=np.int32)
    agree = np.zeros(len(points), dtype=np.int32)
    for view in views:
        camera = (points - view.center) @ view.rotation.T
        front = finite & (camera[:, 2] > 1e-9)
        camera = np.where(front[:, None], camera, 1.0)
        z = camera[:, 2]
        safe = z
        k = view.intrinsics
        u = np.rint(k[0, 0] * camera[:, 0] / safe + k[0, 2]).astype(np.int64)
        v = np.rint(k[1, 1] * camera[:, 1] / safe + k[1, 2]).astype(np.int64)
        height, width = view.depth.shape
        inside = np.nonzero(front & (u >= 0) & (u < width) & (v >= 0) & (v < height))[0]
        if not len(inside):
            continue
        at = view.depth[v[inside], u[inside]]
        nearest_around = _eroded(view.depth)[v[inside], u[inside]]
        depth = z[inside]
        known = np.isfinite(at) & (at > 0) & np.isfinite(nearest_around)
        through[inside] += known & (nearest_around > depth * (1 + tolerance))
        agree[inside] += known & (np.abs(at - depth) <= depth * tolerance)
    return through, agree


def free_space_keep(points: np.ndarray, views: Iterable[DepthMap]) -> np.ndarray:
    """Boolean mask of the points that are not floating in space the cameras saw through.

    All True (nothing removed) when there are fewer than ``MIN_VIEWS`` depth maps or the
    vote would remove more than ``MAX_REMOVED_SHARE`` of the points.
    """

    views = list(views)
    everything = np.ones(len(points), dtype=bool)
    if len(views) < MIN_VIEWS or not len(points):
        return everything
    through, agree = free_space_votes(points, views)
    keep = ~((through >= MIN_THROUGH) & (through >= THROUGH_PER_AGREE * agree))
    if (~keep).mean() > MAX_REMOVED_SHARE:
        return everything
    return keep


__all__ = [
    "MAX_REMOVED_SHARE",
    "METHOD",
    "MIN_THROUGH",
    "MIN_VIEWS",
    "THROUGH_PER_AGREE",
    "TOLERANCE",
    "DepthMap",
    "FreeSpaceFilterError",
    "free_space_keep",
    "free_space_votes",
    "read_dmap",
    "write_dmap",
]
