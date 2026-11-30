"""Photo surface: a synthetic box photographed from four sides, analytic depth maps.

Synthetic geometry and flat-colour "photos" only; passing proves the view choice and the
projection logic, not how sharp a real label comes out.
"""

from __future__ import annotations

import struct
from pathlib import Path

import numpy as np
import pytest

from packlab_core import free_space_filter as fs
from packlab_core import photo_surface as ps

HALF, DISTANCE, FOCAL, SIZE = 20.0, 200.0, 120.0, 64
COLORS = {"+x": (255, 0, 0), "-x": (0, 255, 0), "+y": (0, 0, 255), "-y": (255, 255, 0)}
DIRECTIONS = {"+x": (1, 0, 0), "-x": (-1, 0, 0), "+y": (0, 1, 0), "-y": (0, -1, 0)}


def _box() -> tuple[np.ndarray, np.ndarray]:
    """A closed cube of side 2 * HALF, each face split into many small triangles."""
    steps = 9
    grid = np.linspace(-HALF, HALF, steps)
    vertices, triangles = [], []
    for axis in range(3):
        for sign in (-1.0, 1.0):
            base = len(vertices)
            for a in grid:
                for b in grid:
                    point = [0.0, 0.0, 0.0]
                    point[axis] = sign * HALF
                    point[(axis + 1) % 3], point[(axis + 2) % 3] = a, b
                    vertices.append(point)
            for i in range(steps - 1):
                for j in range(steps - 1):
                    p = base + i * steps + j
                    quad = (p, p + steps, p + steps + 1, p + 1)
                    if sign < 0:
                        quad = quad[::-1]
                    triangles += [(quad[0], quad[1], quad[2]), (quad[0], quad[2], quad[3])]
    return np.array(vertices), np.array(triangles)


def _camera(direction: tuple[float, float, float]) -> tuple[np.ndarray, np.ndarray]:
    forward = -np.array(direction, dtype=float)
    right = np.cross(forward, [0.0, 0.0, 1.0])
    right /= np.linalg.norm(right)
    return np.stack([right, np.cross(forward, right), forward]), DISTANCE * np.array(direction)


def _depth(rotation: np.ndarray, center: np.ndarray) -> np.ndarray:
    """Ray-cast the cube (slab method); depth along the optical axis, 0 where missed."""
    v, u = np.mgrid[0:SIZE, 0:SIZE]
    rays = np.stack([(u - SIZE / 2) / FOCAL, (v - SIZE / 2) / FOCAL, np.ones_like(u, float)], -1)
    world = rays @ rotation
    with np.errstate(divide="ignore", invalid="ignore"):
        low = (-HALF - center) / world
        high = (HALF - center) / world
    near = np.nanmax(np.minimum(low, high), axis=-1)
    far = np.nanmin(np.maximum(low, high), axis=-1)
    return np.where((near <= far) & (near > 0), near, 0.0).astype(np.float32)


def _view(tmp_path: Path, name: str, *, rank: int = 0, direction=None) -> ps.PhotoView:
    rotation, center = _camera(direction or DIRECTIONS[name])
    intrinsics = np.array([[FOCAL, 0, SIZE / 2], [0, FOCAL, SIZE / 2], [0, 0, 1.0]])
    image = tmp_path / f"{name.replace('+', 'p').replace('-', 'm')}-{rank}.png"
    depth_map = fs.DepthMap(intrinsics, rotation, center, _depth(rotation, center), image.name)
    return ps.PhotoView(depth_map, image, np.eye(4), rank)


def _reader(colors: dict[str, tuple[int, int, int]]):
    def read(path: Path) -> np.ndarray | None:
        key = path.name[:2].replace("p", "+").replace("m", "-")
        if key not in colors:
            return None
        return np.full((SIZE * 2, SIZE * 2, 3), colors[key], np.uint8)

    return read


@pytest.fixture
def views(tmp_path) -> list[ps.PhotoView]:
    return [_view(tmp_path, name) for name in DIRECTIONS]


def test_each_face_takes_the_photo_that_faces_it_and_unseen_faces_stay_empty(views) -> None:
    vertices, triangles = _box()
    surface = ps.photo_surface(vertices, triangles, views, spacing=1.0, read=_reader(COLORS))
    points, colors = surface.points, surface.colors
    assert len(points) > 5000
    for name, direction in DIRECTIONS.items():
        face = surface.normals @ np.array(direction, np.float32) > 0.5
        assert face.sum() > 1000, name
        assert (colors[face] == COLORS[name]).all(), name
        # outward normals, so a viewer can leave the far side out
        assert np.allclose(surface.normals[face], direction, atol=1e-5), name
    # No camera looked at the top or the bottom: nothing is invented there.
    assert not (np.abs(surface.normals[:, 2]) > 0.5).any()
    # About one sample per spacing squared on the four photographed faces.
    assert 0.9 < len(points) / (4 * (2 * HALF) ** 2) < 1.1
    assert surface.spacing == 1.0


def test_random_order_makes_any_leading_part_an_even_sampling(views) -> None:
    vertices, triangles = _box()
    surface = ps.photo_surface(vertices, triangles, views, spacing=1.0, read=_reader(COLORS))
    lead = surface.colors[: len(surface.colors) // 10]
    shares = [(lead == COLORS[name]).all(axis=1).mean() for name in DIRECTIONS]
    assert all(0.2 < share < 0.3 for share in shares), shares


def test_a_view_whose_depth_map_shows_another_surface_is_not_used(tmp_path, views) -> None:
    vertices, triangles = _box()
    blocked = views[0]  # +x: its depth map says something stands 50 units in front
    near = np.where(blocked.depth_map.depth > 0, blocked.depth_map.depth - 50.0, 0.0)
    views[0] = ps.PhotoView(
        fs.DepthMap(
            blocked.depth_map.intrinsics,
            blocked.depth_map.rotation,
            blocked.depth_map.center,
            near.astype(np.float32),
            blocked.depth_map.image,
        ),
        blocked.image,
        blocked.matrix,
    )
    surface = ps.photo_surface(vertices, triangles, views, spacing=1.0, read=_reader(COLORS))
    assert not (surface.normals[:, 0] > 0.5).any()
    assert not (surface.colors == COLORS["+x"]).all(axis=1).any()


def test_a_depth_map_hole_does_not_rule_a_view_out(tmp_path, views) -> None:
    vertices, triangles = _box()
    holed = views[0]
    views[0] = ps.PhotoView(
        fs.DepthMap(
            holed.depth_map.intrinsics,
            holed.depth_map.rotation,
            holed.depth_map.center,
            np.zeros_like(holed.depth_map.depth),  # glare: no depth anywhere
            holed.depth_map.image,
        ),
        holed.image,
        holed.matrix,
    )
    surface = ps.photo_surface(vertices, triangles, views, spacing=1.0, read=_reader(COLORS))
    face = surface.normals[:, 0] > 0.5
    assert face.sum() > 1000 and (surface.colors[face] == COLORS["+x"]).all()


def test_the_lower_rank_wins_and_the_higher_rank_only_fills(tmp_path) -> None:
    vertices, triangles = _box()
    oblique = tuple(np.array([1.0, 0.8, 0.0]) / np.linalg.norm([1.0, 0.8, 0.0]))
    first = _view(tmp_path, "+y", rank=0, direction=oblique)  # sees +x and +y, both obliquely
    second = [_view(tmp_path, name, rank=1) for name in ("+x", "-x")]  # square on to +x, -x
    surface = ps.photo_surface(
        vertices, triangles, [*second, first], spacing=1.0, read=_reader(COLORS)
    )
    plus_x = surface.normals[:, 0] > 0.5
    minus_x = surface.normals[:, 0] < -0.5
    assert plus_x.sum() > 1000 and (surface.colors[plus_x] == COLORS["+y"]).all()
    assert minus_x.sum() > 1000 and (surface.colors[minus_x] == COLORS["-x"]).all()


def test_the_surface_matrix_maps_into_the_views_own_units(tmp_path, views) -> None:
    vertices, triangles = _box()
    scale = 0.01  # the scan is in metres-ish units, the surface in mm, and shifted
    matrix = np.diag([scale, scale, scale, 1.0])
    matrix[:3, 3] = (0.3, -0.2, 0.1)
    moved = []
    for view in views:
        d = view.depth_map
        moved.append(
            ps.PhotoView(
                fs.DepthMap(
                    d.intrinsics, d.rotation, d.center * scale + matrix[:3, 3], d.depth * scale
                ),
                view.image,
                matrix,
            )
        )
    surface = ps.photo_surface(vertices, triangles, moved, spacing=1.0, read=_reader(COLORS))
    face = surface.normals[:, 1] < -0.5
    assert face.sum() > 1000 and (surface.colors[face] == COLORS["-y"]).all()


def test_unreadable_photos_and_cancel_give_no_samples(views) -> None:
    vertices, triangles = _box()
    only_x = {name: COLORS[name] for name in ("+x", "-x")}
    surface = ps.photo_surface(vertices, triangles, views, spacing=1.0, read=_reader(only_x))
    assert len(surface.points) and not (np.abs(surface.normals[:, 1]) > 0.5).any()
    cancelled = ps.photo_surface(
        vertices, triangles, views, spacing=1.0, read=_reader(COLORS), cancelled=lambda: True
    )
    assert len(cancelled.points) == 0
    assert len(ps.photo_surface(vertices, triangles, [], read=_reader(COLORS)).points) == 0


def test_the_sample_budget_widens_the_spacing(views, monkeypatch) -> None:
    vertices, triangles = _box()
    monkeypatch.setattr(ps, "MAX_SAMPLES", 2000)
    surface = ps.photo_surface(vertices, triangles, views, spacing=0.1, read=_reader(COLORS))
    assert 1500 < len(surface.points) < 2500
    assert surface.spacing == pytest.approx(np.sqrt(4 * (2 * HALF) ** 2 / 2000))


def test_the_full_resolution_source_photo_is_read_through_its_lens_model(tmp_path) -> None:
    """A source photo four times the depth map's size, split left/right at the optical
    centre: the +y half of the +x face must come out in the colour of its side."""
    vertices, triangles = _box()
    view = _view(tmp_path, "+x")
    big = SIZE * 4
    params = (FOCAL * 4, FOCAL * 4, big / 2, big / 2, 0.02, -0.01, 0.001, -0.001)
    source = ps.SourcePhoto(tmp_path / "source.png", 4, params, big, big)
    view = ps.PhotoView(view.depth_map, view.image, view.matrix, 0, source)

    def read(path: Path) -> np.ndarray | None:
        if path != source.image:
            return np.zeros((SIZE, SIZE, 3), np.uint8)  # the small undistorted copy: black
        image = np.zeros((big, big, 3), np.uint8)
        image[:, : big // 2] = (200, 0, 0)
        image[:, big // 2 :] = (0, 200, 0)
        return image

    surface = ps.photo_surface(vertices, triangles, [view], spacing=1.0, read=read)
    # camera right = forward x up = (-1,0,0) x (0,0,1) = +y: image right is world +y
    right = surface.points[:, 1] > 1.0
    left = surface.points[:, 1] < -1.0
    assert right.sum() > 300 and (surface.colors[right] == (0, 200, 0)).all()
    assert left.sum() > 300 and (surface.colors[left] == (200, 0, 0)).all()


def test_lens_models_agree_with_the_pinhole_when_undistorted() -> None:
    x, y = np.array([0.0, 0.1, -0.2]), np.array([0.0, -0.05, 0.3])
    pinhole = ps.SourcePhoto(Path("a"), 1, (800.0, 810.0, 320.0, 240.0), 640, 480)
    opencv = ps.SourcePhoto(Path("a"), 4, (800.0, 810.0, 320.0, 240.0, 0, 0, 0, 0), 640, 480)
    radial = ps.SourcePhoto(Path("a"), 2, (800.0, 320.0, 240.0, 0.1), 640, 480)
    u, v = pinhole.pixels(x, y)
    assert np.allclose(u, 800 * x + 320 - 0.5) and np.allclose(v, 810 * y + 240 - 0.5)
    assert np.allclose(opencv.pixels(x, y), (u, v))
    r2 = x * x + y * y
    assert np.allclose(radial.pixels(x, y)[0], 800 * x * (1 + 0.1 * r2) + 320 - 0.5)
    k1, k2, p1, p2 = 0.03, -0.02, 0.001, 0.002
    full = ps.SourcePhoto(Path("a"), 4, (800.0, 810.0, 320.0, 240.0, k1, k2, p1, p2), 640, 480)
    radial_term = 1 + k1 * r2 + k2 * r2 * r2
    expected_u = 800 * (x * radial_term + 2 * p1 * x * y + p2 * (r2 + 2 * x * x)) + 320 - 0.5
    expected_v = 810 * (y * radial_term + p1 * (r2 + 2 * y * y) + 2 * p2 * x * y) + 240 - 0.5
    assert np.allclose(full.pixels(x, y), (expected_u, expected_v))


def _colmap_model(folder: Path, cameras, images) -> None:
    folder.mkdir(parents=True)
    with (folder / "cameras.bin").open("wb") as handle:
        handle.write(struct.pack("<Q", len(cameras)))
        for camera_id, model, width, height, params in cameras:
            handle.write(struct.pack("<iiQQ", camera_id, model, width, height))
            handle.write(struct.pack(f"<{len(params)}d", *params))
    with (folder / "images.bin").open("wb") as handle:
        handle.write(struct.pack("<Q", len(images)))
        for image_id, camera_id, name in images:
            handle.write(struct.pack("<I", image_id) + struct.pack("<7d", 1, 0, 0, 0, 0, 0, 0))
            handle.write(struct.pack("<I", camera_id) + name.encode() + b"\0")
            handle.write(struct.pack("<Q", 2) + bytes(48))  # two 2D points to step over


def test_build_views_pairs_depth_maps_with_their_source_photos(tmp_path) -> None:
    outputs = tmp_path / "outputs"
    mvs, dense, originals = outputs / "mvs", outputs / "dense" / "images", outputs / "colmap/images"
    for folder in (mvs, dense, originals):
        folder.mkdir(parents=True)
    rotation, center = _camera((1, 0, 0))
    intrinsics = np.array([[FOCAL, 0, SIZE / 2], [0, FOCAL, SIZE / 2], [0, 0, 1.0]])
    depth = _depth(rotation, center)
    for index, name in enumerate(("a.jpg", "b.jpg", "c.jpg")):
        (dense / name).write_bytes(b"x")
        if name != "c.jpg":
            (originals / name).write_bytes(b"x")  # c: the original is gone
        view = fs.DepthMap(intrinsics, rotation, center, depth, f"../dense/images/{name}")
        fs.write_dmap(mvs / f"depth{index:04d}.dmap", view)
    (mvs / "depth0009.dmap").write_bytes(b"not a depth map")
    _colmap_model(
        outputs / "colmap" / "sparse" / "0",
        [
            (1, 4, 4032, 3024, (3000.0, 3000.0, 2016.0, 1512.0, 0.01, 0, 0, 0)),
            (2, 8, 10, 10, (1.0,) * 4),
        ],
        [(1, 1, "a.jpg"), (2, 2, "b.jpg"), (3, 1, "c.jpg")],
    )
    matrix = np.eye(4)
    views = ps.build_views(mvs, matrix, rank=1)
    assert [view.image.name for view in views] == ["a.jpg", "b.jpg", "c.jpg"]
    assert all(view.rank == 1 and view.matrix is matrix for view in views)
    assert views[0].source is not None and views[0].source.image == originals / "a.jpg"
    assert views[0].source.model == 4 and views[0].source.width == 4032
    assert views[1].source is None  # fisheye model: not projected, the undistorted copy is used
    assert views[2].source is None
    assert fs.read_dmap(mvs / "depth0000.dmap").image == "../dense/images/a.jpg"
    # A model that cannot be read is no error: every view falls back to its undistorted copy.
    (outputs / "colmap" / "sparse" / "0" / "cameras.bin").write_bytes(b"\1")
    assert all(view.source is None for view in ps.build_views(mvs, matrix))


def test_ply_carries_the_mark_the_spacing_and_every_sample(tmp_path, views) -> None:
    vertices, triangles = _box()
    surface = ps.photo_surface(vertices, triangles, views, spacing=2.0, read=_reader(COLORS))
    path = tmp_path / "part-photo.ply"
    ps.write_ply(path, surface)
    data = path.read_bytes()
    header, _, body = data.partition(b"end_header\n")
    assert f"comment {ps.PLY_MARK} spacing 2.000000".encode() in header
    assert f"element vertex {len(surface.points)}".encode() in header
    assert len(body) == len(surface.points) * 27
    table = np.frombuffer(
        body,
        dtype=[(n, "<f4") for n in ("x", "y", "z", "nx", "ny", "nz")]
        + [(n, "u1") for n in ("red", "green", "blue")],
    )
    assert np.array_equal(table["x"], surface.points[:, 0])
    assert np.array_equal(table["nz"], surface.normals[:, 2])
    assert np.array_equal(table["blue"], surface.colors[:, 2])


def test_a_gradient_photo_lands_where_an_independent_projection_puts_it(tmp_path) -> None:
    """Both image axes, a rotated and scaled surface frame, and the small-photo fallback."""
    vertices, triangles = _box()
    angle = np.radians(37.0)
    turn = np.array(
        [[np.cos(angle), -np.sin(angle), 0], [np.sin(angle), np.cos(angle), 0], [0, 0, 1.0]]
    )
    scale, shift = 0.5, np.array([3.0, -2.0, 1.0])
    matrix = np.eye(4)
    matrix[:3, :3], matrix[:3, 3] = scale * turn, shift
    views, images = [], {}
    for name, direction in DIRECTIONS.items():
        rotation, center = _camera(direction)
        rotation, center = rotation @ turn.T, scale * turn @ center + shift
        intrinsics = np.array([[FOCAL, 0, SIZE / 2], [0, FOCAL, SIZE / 2], [0, 0, 1.0]])
        depth = _depth(*_camera(direction)) * scale
        image = tmp_path / f"{name}.png"
        v, u = np.mgrid[0 : SIZE * 2, 0 : SIZE * 2]
        images[image] = np.stack([u, v, np.full_like(u, 7)], -1).astype(np.uint8)
        views.append(
            ps.PhotoView(
                fs.DepthMap(intrinsics, rotation, center, depth, image.name), image, matrix
            )
        )
    surface = ps.photo_surface(vertices, triangles, views, spacing=1.0, read=images.get)
    assert len(surface.points) > 5000
    worst = 0.0
    for view in views:
        world = surface.points.astype(float) @ matrix[:3, :3].T + shift
        camera = (world - view.depth_map.center) @ view.depth_map.rotation.T
        toward = surface.normals @ turn.T @ (view.depth_map.center - shift) > 0.5 * DISTANCE * scale
        expected_u = (FOCAL * camera[:, 0] / camera[:, 2] + SIZE / 2) * 2
        expected_v = (FOCAL * camera[:, 1] / camera[:, 2] + SIZE / 2) * 2
        assert toward.sum() > 1000
        worst = max(
            worst,
            float(np.abs(surface.colors[toward, 0] - expected_u[toward]).max()),
            float(np.abs(surface.colors[toward, 1] - expected_v[toward]).max()),
        )
    assert worst <= 1.0, worst


def test_a_source_photo_of_another_shape_falls_back_to_the_undistorted_copy(tmp_path) -> None:
    """An original that is not the calibrated pixel grid (turned, cropped) is never sampled."""
    vertices, triangles = _box()
    view = _view(tmp_path, "+x")
    source = ps.SourcePhoto(tmp_path / "source.png", 1, (480.0, 480.0, 128.0, 128.0), 256, 256)
    view = ps.PhotoView(view.depth_map, view.image, view.matrix, 0, source)

    def read(path: Path) -> np.ndarray | None:
        if path == source.image:
            return np.full((256, 192, 3), (9, 9, 9), np.uint8)  # portrait, not 256 x 256
        return np.full((SIZE, SIZE, 3), COLORS["+x"], np.uint8)

    surface = ps.photo_surface(vertices, triangles, [view], spacing=1.0, read=read)
    assert len(surface.points) > 1000 and (surface.colors == COLORS["+x"]).all()


def test_photos_are_read_as_stored_whatever_their_exif_orientation(tmp_path) -> None:
    import cv2

    ok, encoded = cv2.imencode(".jpg", np.zeros((30, 40, 3), np.uint8))
    assert ok
    data = encoded.tobytes()
    # APP1 Exif segment with Orientation = 6 (turn 90 degrees), inserted after SOI.
    tiff = b"II*\x00\x08\x00\x00\x00\x01\x00\x12\x01\x03\x00\x01\x00\x00\x00\x06\x00\x00\x00\x00\x00\x00\x00"
    exif = b"Exif\x00\x00" + tiff
    segment = b"\xff\xe1" + (len(exif) + 2).to_bytes(2, "big") + exif
    path = tmp_path / "turned.jpg"
    path.write_bytes(data[:2] + segment + data[2:])
    assert ps.read_photo(path).shape == (30, 40, 3)
    assert ps.read_photo(tmp_path / "missing.jpg") is None


def _facing_x(tmp_path: Path, count: int) -> list[ps.PhotoView]:
    """``count`` photos of the +x face: one square on, the others a little to each side."""
    tilts = [(0.0, 0.0), (0.3, 0.0), (-0.3, 0.0), (0.0, 0.3), (0.0, -0.3)][:count]
    views = []
    for number, (y, z) in enumerate(tilts):
        direction = np.array([1.0, y, z]) / np.linalg.norm([1.0, y, z])
        view = _view(tmp_path, "+x", rank=0, direction=tuple(direction))
        image = tmp_path / f"x{number}.png"
        views.append(ps.PhotoView(view.depth_map, image, view.matrix, 0))
    return views


def _print_reader(levels: dict[str, int]):
    """Photos of a fine checker (print) around each photo's own brightness level."""

    def read(path: Path) -> np.ndarray | None:
        if path.name not in levels:
            return None
        v, u = np.mgrid[0 : SIZE * 2, 0 : SIZE * 2]
        value = levels[path.name] + 20 * (((u // 4) + (v // 4)) % 2) - 10
        return np.repeat(value[:, :, None], 3, axis=2).astype(np.uint8)

    return read


def test_the_base_colour_is_what_the_photos_agree_on_and_the_detail_stays(tmp_path) -> None:
    """The square-on photo is overexposed (glare); four others agree. The face takes their
    brightness, and keeps the square-on photo's print contrast."""
    vertices, triangles = _box()
    views = _facing_x(tmp_path, 5)
    levels = {f"x{number}.png": 100 for number in range(5)} | {"x0.png": 180}
    surface = ps.photo_surface(vertices, triangles, views, spacing=0.5, read=_print_reader(levels))
    face = surface.normals[:, 0] > 0.5
    assert face.sum() > 5000
    value = surface.colors[face, 0].astype(float)
    assert abs(value.mean() - 100) < 4  # was 180: the one photo's exposure
    alone = ps.photo_surface(
        vertices, triangles, views[:1], spacing=0.5, read=_print_reader(levels)
    )
    kept = alone.colors[alone.normals[:, 0] > 0.5, 0].astype(float)
    assert abs(kept.mean() - 180) < 2  # one photo: nothing to agree with, nothing changes
    assert abs(value.std() - kept.std()) < 1.5 and kept.std() > 5  # the print is still there


def test_two_photos_cannot_outvote_one_and_cancel_during_the_agreement_gives_nothing(
    tmp_path,
) -> None:
    vertices, triangles = _box()
    views = _facing_x(tmp_path, 5)
    levels = {"x0.png": 180, "x1.png": 100}  # the others cannot be read
    surface = ps.photo_surface(vertices, triangles, views, spacing=0.5, read=_print_reader(levels))
    face = surface.normals[:, 0] > 0.5
    assert abs(surface.colors[face, 0].astype(float).mean() - 180) < 12
    calls = []

    def cancelled() -> bool:
        calls.append(1)
        return len(calls) > 3  # after the single photos were read, inside the agreement

    levels = {f"x{number}.png": 100 for number in range(5)}
    none = ps.photo_surface(
        vertices, triangles, views, spacing=0.5, read=_print_reader(levels), cancelled=cancelled
    )
    assert len(none.points) == 0


def test_a_photo_of_another_scan_does_not_vote(tmp_path) -> None:
    """The agreement is among the photos of the sample's own scan (rank): a second scan is
    registered less tightly and exposed differently."""
    vertices, triangles = _box()
    first = _facing_x(tmp_path, 3)
    second = [
        ps.PhotoView(v.depth_map, tmp_path / f"y{i}.png", v.matrix, 1)
        for i, v in enumerate(_facing_x(tmp_path, 5))
    ]
    levels = {f"x{i}.png": 100 for i in range(3)} | {f"y{i}.png": 220 for i in range(5)}
    surface = ps.photo_surface(
        vertices, triangles, first + second, spacing=0.5, read=_print_reader(levels)
    )
    face = surface.normals[:, 0] > 0.5
    assert abs(surface.colors[face, 0].astype(float).mean() - 100) < 4


def test_photos_that_agree_change_nothing_and_the_result_is_repeatable(tmp_path) -> None:
    vertices, triangles = _box()
    views = _facing_x(tmp_path, 5)
    levels = {f"x{number}.png": 120 for number in range(5)}
    read = _print_reader(levels)
    alone = ps.photo_surface(vertices, triangles, views[:1], spacing=0.5, read=read)
    first = ps.photo_surface(vertices, triangles, views, spacing=0.5, read=read)
    again = ps.photo_surface(vertices, triangles, views, spacing=0.5, read=read)
    assert np.array_equal(first.colors, again.colors) and np.array_equal(first.points, again.points)
    face = first.normals[:, 0] > 0.5
    lone = alone.colors[alone.normals[:, 0] > 0.5, 0].astype(float)
    # The other photos see the same print a pixel apart: the base stays, to within a level or two.
    assert abs(first.colors[face, 0].astype(float).mean() - lone.mean()) < 2


def test_the_median_of_an_even_number_of_photos_is_between_the_middle_two() -> None:
    group = np.array([0, 0, 0, 0, 2, 2, 2])
    values = np.array([[100.0], [200.0], [100.0], [200.0], [5.0], [9.0], [7.0]], np.float32)
    median, count = ps._group_median(group, values, 3)
    assert count.tolist() == [4, 0, 3]
    assert median[:, 0].tolist() == [150.0, 0.0, 7.0]


def _fixed_votes(row, colour, number):
    def votes(points, normals, ranks, views, read, cancelled):
        return row, colour.astype(np.float32), number

    return votes


def test_photos_that_show_one_side_of_an_edge_do_not_recolour_the_other(monkeypatch) -> None:
    """A cell half bright, half dark, coloured correctly; three photos show only the bright
    half, two show all of it, and every photo agrees with the chosen one where it looks."""
    monkeypatch.setattr(ps, "BASE_EVERY", 1)
    x = np.linspace(0.05, 3.95, 40)
    points = np.stack([x, np.full(40, 0.5), np.zeros(40)], axis=1)
    normals = np.tile([0.0, 0.0, 1.0], (40, 1))
    colors = np.where(x[:, None] < 2, 200, 50).repeat(3, axis=1).astype(np.uint8)
    rows, numbers = [], []
    for photo in range(5):
        seen = np.nonzero(x < 2)[0] if photo < 3 else np.arange(40)
        rows.append(seen)
        numbers.append(np.full(len(seen), photo))
    row, number = np.concatenate(rows), np.concatenate(numbers)
    monkeypatch.setattr(ps, "_votes", _fixed_votes(row, colors[row], number))
    views = [object()] * 5
    out = ps._agreed_base(points, normals, colors, np.zeros(40, int), views, None, lambda: False)
    assert np.array_equal(out, colors)


def test_the_change_fades_where_the_photos_thin_out(monkeypatch) -> None:
    """Three photos (enough) on one stretch, two beyond it: no step at the border."""
    monkeypatch.setattr(ps, "BASE_EVERY", 1)
    x = np.linspace(0.05, 39.95, 400)
    points = np.stack([x, np.full(400, 0.5), np.zeros(400)], axis=1)
    normals = np.tile([0.0, 0.0, 1.0], (400, 1))
    colors = np.full((400, 3), 200, np.uint8)
    rows, numbers = [], []
    for photo in range(3):
        seen = np.arange(400) if photo < 2 else np.nonzero(x > 20)[0]
        rows.append(seen)
        numbers.append(np.full(len(seen), photo))
    row, number = np.concatenate(rows), np.concatenate(numbers)
    votes = np.full((len(row), 3), 100, np.float32)
    monkeypatch.setattr(ps, "_votes", _fixed_votes(row, votes, number))
    out = ps._agreed_base(
        points, normals, colors, np.zeros(400, int), [object()] * 3, None, lambda: False
    )[:, 0].astype(int)
    assert out[x < 15].min() == 200 and out[x > 25].max() == 100
    assert np.abs(np.diff(out)).max() <= 30  # a ramp over the cell, not a 100-level step
