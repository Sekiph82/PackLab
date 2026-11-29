"""Photo-coloured surface points: the build's own photos laid on a part's surface.

A dense MVS cloud has one colour per reconstructed point, too coarse to read a label,
while the photos as taken resolve several times finer on the part (one owner bottle
scan, 2026-11-29, unverified by any reference: points about 0.7 mm apart, 12-megapixel
photos about 0.16 mm per pixel). This module samples a surface mesh much more finely
than the cloud and gives every sample the colour of the photo that looked at it most
squarely:

* triangles choose their photo together, one ``PATCH_MM`` cell (and facing direction) at
  a time: the view whose camera faces the patch most directly (``MIN_FACING``). Per triangle, a view is left out
  when its depth map puts another surface in front of the triangle or sees past it
  (``VISIBILITY_TOLERANCE``); a depth-map hole (glare) is not evidence either way;
* a view of a lower ``rank`` wins wherever one qualifies. Two scans of one part are
  registered to each other less tightly than the photos inside one scan, so mixing them
  triangle by triangle blurs print; the second scan only fills what the first never saw;
* the triangle's samples are read from that photo with bilinear interpolation: from the
  full-resolution original through its COLMAP lens model when available, else from the
  smaller undistorted copy the depth maps were made from.

Visual only. Limits, stated plainly:

* The colours are the photos as taken: glare, shadows and exposure steps between
  neighbouring patches stay visible, and a patch seam can cut through a glyph.
* A triangle no camera faced gets no samples (a hole); nothing is invented.
* The surface position is the mesh's; where the mesh is off by a fraction of a
  millimetre the picture is shifted by about as much. Nothing here is a measurement.
"""

from __future__ import annotations

import struct
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .free_space_filter import DepthMap, FreeSpaceFilterError, read_dmap

METHOD = "mesh_area_samples_patch_frontal_dmap_visible_source_photo_v1"
SPACING_MM = 0.09  # mean sample spacing: random samples need about half the photo pixel
MAX_SAMPLES = 4_000_000  # the spacing is widened to stay under this (file size, memory)
MIN_FACING = 0.3  # cosine between the patch's outward normal and the direction to the camera
MIN_OWN_FACING = 0.1  # the same for a single triangle inside a patch
PATCH_MM = 8.0  # triangles in one cell of this size choose their photo together
VISIBILITY_TOLERANCE = 0.01  # relative depth; about 3 mm at a 300 mm camera distance
SEED = 0
# Read by the Studio viewer: an oriented surface sampling, drawn without its far side.
PLY_MARK = "packlab-oriented-surface-points"

# COLMAP camera models this module can project with: id -> parameter count.
# 0 SIMPLE_PINHOLE f cx cy; 1 PINHOLE fx fy cx cy; 2 SIMPLE_RADIAL f cx cy k;
# 3 RADIAL f cx cy k1 k2; 4 OPENCV fx fy cx cy k1 k2 p1 p2.
_COLMAP_PARAMS = {0: 3, 1: 4, 2: 4, 3: 5, 4: 8}
# Parameter counts of the other COLMAP models, only to step over them in cameras.bin.
_COLMAP_OTHER = {5: 8, 6: 12, 7: 5, 8: 4, 9: 5, 10: 12}


@dataclass(frozen=True, slots=True)
class SourcePhoto:
    """The photo as taken (full resolution, lens distortion still in it) with the COLMAP
    camera it was calibrated as. Same pose as the depth map's undistorted view."""

    image: Path
    model: int  # COLMAP camera model id, a key of ``_COLMAP_PARAMS``
    params: tuple[float, ...]
    width: int  # the size the camera parameters refer to
    height: int

    def pixels(self, x: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Normalized camera coordinates (X/Z, Y/Z) -> pixel array coordinates."""

        p = self.params
        if self.model in (0, 2, 3):
            fx = fy = p[0]
            cx, cy, extra = p[1], p[2], p[3:]
        else:
            fx, fy, cx, cy = p[:4]
            extra = p[4:]
        r2 = x * x + y * y
        if self.model == 4:
            k1, k2, p1, p2 = extra
            radial = 1 + k1 * r2 + k2 * r2 * r2
            xd = x * radial + 2 * p1 * x * y + p2 * (r2 + 2 * x * x)
            yd = y * radial + p1 * (r2 + 2 * y * y) + 2 * p2 * x * y
        else:
            k1 = extra[0] if extra else 0.0
            k2 = extra[1] if len(extra) > 1 else 0.0
            radial = 1 + k1 * r2 + k2 * r2 * r2
            xd, yd = x * radial, y * radial
        # COLMAP puts the centre of the first pixel at (0.5, 0.5).
        return fx * xd + cx - 0.5, fy * yd + cy - 0.5


def read_colmap_source_cameras(sparse_dir: Path, images_dir: Path) -> dict[str, SourcePhoto]:
    """Photo file name -> its full-resolution source photo, from a binary COLMAP model.

    Photos whose camera model is not supported, or whose file is missing, are left out;
    an unreadable model gives an empty result (the caller then uses the undistorted photos).
    """

    cameras: dict[int, tuple[int, int, int, tuple[float, ...]]] = {}
    found: dict[str, SourcePhoto] = {}
    try:
        with (Path(sparse_dir) / "cameras.bin").open("rb") as handle:
            (count,) = struct.unpack("<Q", handle.read(8))
            for _ in range(count):
                camera_id, model, width, height = struct.unpack("<iiQQ", handle.read(24))
                size = _COLMAP_PARAMS.get(model) or _COLMAP_OTHER[model]
                params = struct.unpack(f"<{size}d", handle.read(8 * size))
                cameras[camera_id] = (model, int(width), int(height), params)
        with (Path(sparse_dir) / "images.bin").open("rb") as handle:
            (count,) = struct.unpack("<Q", handle.read(8))
            for _ in range(count):
                handle.seek(4 + 32 + 24, 1)  # image id, rotation, translation
                (camera_id,) = struct.unpack("<I", handle.read(4))
                name = bytearray()
                while (byte := handle.read(1)) not in (b"\0", b""):
                    name += byte
                (points,) = struct.unpack("<Q", handle.read(8))
                handle.seek(24 * points, 1)
                model, width, height, params = cameras[camera_id]
                image = Path(images_dir) / name.decode("utf-8")
                if model in _COLMAP_PARAMS and image.is_file():
                    found[image.name] = SourcePhoto(image, model, params, width, height)
    except (OSError, struct.error, KeyError, UnicodeError):
        return {}
    return found


@dataclass(frozen=True, slots=True)
class PhotoView:
    """One photo with its depth map. ``matrix`` (4x4) maps the surface's coordinates
    into the depth map's world units. ``image`` is the undistorted photo the depth map
    was made from; ``source``, when known, is the sharper full-resolution original."""

    depth_map: DepthMap
    image: Path
    matrix: np.ndarray
    rank: int = 0  # lower wins wherever it qualifies (see the module text)
    source: SourcePhoto | None = None


@dataclass(frozen=True, slots=True)
class PhotoSurface:
    points: np.ndarray  # (N, 3) float32, the surface's own coordinates; random order
    colors: np.ndarray  # (N, 3) uint8 RGB
    normals: np.ndarray  # (N, 3) float32 outward unit normals
    spacing: float  # mean distance between neighbouring samples


def build_views(mvs_dir: Path, matrix: np.ndarray, rank: int = 0) -> list[PhotoView]:
    """The photo views of one Build-model output folder (``outputs/mvs``).

    ``matrix`` maps the surface's coordinates into this build's units. Depth maps that
    cannot be read are skipped. The lens models are read from ``colmap/sparse/0``; a build
    whose dense stage used another sparse model would project with slightly different
    intrinsics (a small shift of the picture, nothing else).
    """

    mvs_dir = Path(mvs_dir)
    colmap = mvs_dir.parent / "colmap"
    sources = read_colmap_source_cameras(colmap / "sparse" / "0", colmap / "images")
    views = []
    for path in sorted(mvs_dir.glob("depth*.dmap")):
        try:
            depth_map = read_dmap(path)
        except (OSError, FreeSpaceFilterError):
            continue
        if not depth_map.image:
            continue
        image = mvs_dir / depth_map.image
        views.append(PhotoView(depth_map, image, matrix, rank, sources.get(image.name)))
    return views


def _face_normals(vertices: np.ndarray, triangles: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Unit outward normals (by the mesh's signed volume) and triangle areas."""

    a, b, c = (vertices[triangles[:, k]] for k in range(3))
    cross = np.cross(b - a, c - a)
    length = np.linalg.norm(cross, axis=1)
    centre = vertices.mean(axis=0)
    volume = np.einsum("ij,ij->i", a - centre, cross).sum()
    normals = cross / np.where(length > 0, length, 1.0)[:, None]
    return (normals if volume >= 0 else -normals), length / 2


def _toward(normal: np.ndarray, at: np.ndarray, view: PhotoView) -> np.ndarray:
    """Cosine between each surface normal and the direction from ``at`` to the camera;
    ``at`` is already in the view's world units, ``normal`` in the surface's."""

    linear = view.matrix[:3, :3]
    scale = float(np.cbrt(abs(np.linalg.det(linear)))) or 1.0
    to_camera = view.depth_map.center - at
    distance = np.linalg.norm(to_camera, axis=1)
    cosine = np.einsum("ij,ij->i", normal @ linear.T / scale, to_camera)
    return np.asarray(cosine / np.where(distance > 0, distance, 1.0))


def choose_views(
    vertices: np.ndarray, triangles: np.ndarray, views: Sequence[PhotoView]
) -> np.ndarray:
    """Per triangle: index of the view its photo comes from, -1 when no view qualifies."""

    normals, area = _face_normals(vertices, triangles)
    centroids = vertices[triangles].mean(axis=1)
    # One direction per patch: neighbouring triangles of a lumpy scan mesh would otherwise
    # each pick a different photo, and every switch shifts the print a little (blur).
    # A patch never reaches round a sharp edge (the faces of a carton): triangles are also
    # kept apart by the axis their normal points along most.
    major = np.argmax(np.abs(normals), axis=1)
    side = major * 2 + (normals[np.arange(len(normals)), major] > 0)
    _cells, patch = np.unique(
        np.c_[np.floor(centroids / PATCH_MM).astype(np.int64), side], axis=0, return_inverse=True
    )
    patch = patch.reshape(-1)
    weight = np.bincount(patch, area)
    weight = np.where(weight > 0, weight, 1.0)[:, None]
    patch_normal = np.stack([np.bincount(patch, normals[:, k] * area) for k in range(3)], axis=1)
    length = np.linalg.norm(patch_normal, axis=1)
    patch_normal = (patch_normal / np.where(length > 0, length, 1.0)[:, None])[patch]
    patch_centre = (
        np.stack([np.bincount(patch, centroids[:, k] * area) for k in range(3)], axis=1) / weight
    )[patch]
    best = np.full(len(triangles), -1, dtype=np.int32)
    score = np.full(len(triangles), MIN_FACING)
    rank = None
    for index in sorted(range(len(views)), key=lambda item: views[item].rank):
        view = views[index]
        if view.rank != rank:
            rank = view.rank
            score[best >= 0] = np.inf  # settled by a lower rank
        linear, shift = view.matrix[:3, :3], view.matrix[:3, 3]
        world = centroids @ linear.T + shift
        dmap = view.depth_map
        facing = _toward(patch_normal, patch_centre @ linear.T + shift, view)
        own = _toward(normals, world, view)  # the triangle itself must not be turned away
        camera = (world - dmap.center) @ dmap.rotation.T
        z = camera[:, 2]
        candidate = np.nonzero((facing > score) & (own > MIN_OWN_FACING) & (z > 1e-9))[0]
        if not len(candidate):
            continue
        k = dmap.intrinsics
        u = np.rint(k[0, 0] * camera[candidate, 0] / z[candidate] + k[0, 2]).astype(np.int64)
        v = np.rint(k[1, 1] * camera[candidate, 1] / z[candidate] + k[1, 2]).astype(np.int64)
        height, width = dmap.depth.shape
        inside = (u >= 0) & (u < width) & (v >= 0) & (v < height)
        candidate, u, v = candidate[inside], u[inside], v[inside]
        seen = dmap.depth[v, u]
        known = np.isfinite(seen) & (seen > 0)
        # Another surface in front, or the camera saw past this spot: not this photo.
        wrong = known & (np.abs(seen - z[candidate]) > z[candidate] * VISIBILITY_TOLERANCE)
        candidate = candidate[~wrong]
        best[candidate] = index
        score[candidate] = facing[candidate]
    return best


def _sample(
    vertices: np.ndarray, triangles: np.ndarray, area: np.ndarray, spacing: float
) -> tuple[np.ndarray, np.ndarray]:
    """Random points at about ``spacing`` apart: (points, index of each point's triangle)."""

    rng = np.random.default_rng(SEED)
    # Stochastic rounding keeps the density even across triangles smaller than a sample.
    count = np.floor(area / spacing**2 + rng.random(len(area))).astype(np.int64)
    owner = np.repeat(np.arange(len(triangles)), count)
    r1, r2 = np.sqrt(rng.random(len(owner))), rng.random(len(owner))
    a, b, c = (vertices[triangles[owner, k]] for k in range(3))
    points = (1 - r1)[:, None] * a + (r1 * (1 - r2))[:, None] * b + (r1 * r2)[:, None] * c
    return points, owner


def read_photo(path: Path) -> np.ndarray | None:
    """An image file as (height, width, 3) RGB uint8, or None when it cannot be read."""

    import cv2

    try:
        data = np.fromfile(str(path), dtype=np.uint8)
    except OSError:
        return None
    # The stored pixel grid, never turned by an EXIF orientation tag: the camera
    # calibration (COLMAP, OpenMVS) refers to the pixels as stored.
    flags = cv2.IMREAD_COLOR | cv2.IMREAD_IGNORE_ORIENTATION
    image = cv2.imdecode(data, flags) if len(data) else None
    return None if image is None else image[:, :, ::-1]


def _same_shape(image: np.ndarray, width: int, height: int) -> bool:
    """True when the image is the calibrated pixel grid, possibly resized evenly."""

    if width < 1 or height < 1:
        return False
    across, down = image.shape[1] / width, image.shape[0] / height
    return abs(across - down) <= 0.01 * max(across, down)


def photo_surface(
    vertices: np.ndarray,
    triangles: np.ndarray,
    views: Sequence[PhotoView],
    *,
    spacing: float = SPACING_MM,
    read: Callable[[Path], np.ndarray | None] = read_photo,
    cancelled: Callable[[], bool] = lambda: False,
) -> PhotoSurface:
    """Photo-coloured samples of a mesh, with each sample's outward normal so a viewer
    can hide the far side.

    Triangles no view faces, and those whose photo cannot be read, give no samples.
    Empty when cancelled.
    """

    vertices = np.asarray(vertices, dtype=np.float64)
    triangles = np.asarray(triangles, dtype=np.int64)
    none = np.empty((0, 3), np.float32)
    empty = PhotoSurface(none, np.empty((0, 3), np.uint8), none, spacing)
    if not len(triangles) or not len(views):
        return empty
    chosen = choose_views(vertices, triangles, views)
    visible = chosen >= 0
    if not visible.any():
        return empty
    normals, area = _face_normals(vertices, triangles)
    triangles, chosen = triangles[visible], chosen[visible]
    normals, area = normals[visible], area[visible]
    spacing = max(spacing, float(np.sqrt(area.sum() / MAX_SAMPLES)))
    points, owner = _sample(vertices, triangles, area, spacing)
    view_of = chosen[owner]
    colors = np.zeros((len(points), 3), np.uint8)
    keep = np.zeros(len(points), dtype=bool)
    for index in np.unique(view_of).tolist():
        if cancelled():
            return empty
        view = views[index]
        source = view.source
        image = None if source is None else read(source.image)
        if image is not None and source is not None:
            if not _same_shape(image, source.width, source.height):
                image = None  # not the grid the lens model was calibrated on
        if image is None:
            source, image = None, read(view.image)
        if image is None or image.shape[0] < 2 or image.shape[1] < 2:
            continue
        rows = np.nonzero(view_of == index)[0]
        dmap = view.depth_map
        if source is None and not _same_shape(image, dmap.depth.shape[1], dmap.depth.shape[0]):
            continue
        world = points[rows] @ view.matrix[:3, :3].T + view.matrix[:3, 3]
        camera = (world - dmap.center) @ dmap.rotation.T
        x, y = camera[:, 0] / camera[:, 2], camera[:, 1] / camera[:, 2]
        if source is not None:
            u, v = source.pixels(x, y)
            u = (u + 0.5) * image.shape[1] / source.width - 0.5
            v = (v + 0.5) * image.shape[0] / source.height - 0.5
        else:
            depth_h, depth_w = dmap.depth.shape
            k = dmap.intrinsics
            # The depth map's pinhole, rescaled to the photo's own resolution.
            u = (k[0, 0] * x + k[0, 2]) * image.shape[1] / depth_w
            v = (k[1, 1] * y + k[1, 2]) * image.shape[0] / depth_h
        inside = (u >= 0) & (u <= image.shape[1] - 1) & (v >= 0) & (v <= image.shape[0] - 1)
        rows, u, v = rows[inside], u[inside], v[inside]
        if not len(rows):
            continue
        # Bilinear by hand: cv2.remap refuses more than 32,767 samples per map row.
        u0 = np.minimum(u.astype(np.int64), image.shape[1] - 2)
        v0 = np.minimum(v.astype(np.int64), image.shape[0] - 2)
        fu, fv = (u - u0)[:, None], (v - v0)[:, None]
        top = image[v0, u0] * (1 - fu) + image[v0, u0 + 1] * fu
        bottom = image[v0 + 1, u0] * (1 - fu) + image[v0 + 1, u0 + 1] * fu
        colors[rows] = np.rint(top * (1 - fv) + bottom * fv).astype(np.uint8)
        keep[rows] = True
    # Random order: any leading part is an even, thinner sampling (viewers draw a prefix).
    order = np.random.default_rng(SEED).permutation(np.nonzero(keep)[0])
    return PhotoSurface(
        points[order].astype(np.float32),
        colors[order],
        normals[owner[order]].astype(np.float32),
        spacing,
    )


def write_ply(path: Path, surface: PhotoSurface) -> None:
    """Binary PLY: float xyz, float normal, uchar rgb; the header carries the spacing."""

    table = np.empty(
        len(surface.points),
        dtype=[(name, "<f4") for name in ("x", "y", "z", "nx", "ny", "nz")]
        + [(name, "u1") for name in ("red", "green", "blue")],
    )
    for index, name in enumerate(("x", "y", "z")):
        table[name] = surface.points[:, index]
        table["n" + name] = surface.normals[:, index]
    for index, name in enumerate(("red", "green", "blue")):
        table[name] = surface.colors[:, index]
    header = [
        "ply",
        "format binary_little_endian 1.0",
        f"comment {PLY_MARK} spacing {surface.spacing:.6f}",
        f"element vertex {len(table)}",
        *(f"property float {name}" for name in ("x", "y", "z", "nx", "ny", "nz")),
        *(f"property uchar {name}" for name in ("red", "green", "blue")),
        "end_header",
    ]
    with Path(path).open("wb") as handle:
        handle.write(("\n".join(header) + "\n").encode("ascii"))
        handle.write(table.tobytes())


__all__ = [
    "MAX_SAMPLES",
    "METHOD",
    "MIN_FACING",
    "PATCH_MM",
    "PLY_MARK",
    "SPACING_MM",
    "VISIBILITY_TOLERANCE",
    "PhotoSurface",
    "PhotoView",
    "SourcePhoto",
    "build_views",
    "choose_views",
    "photo_surface",
    "read_colmap_source_cameras",
    "read_photo",
    "write_ply",
]
