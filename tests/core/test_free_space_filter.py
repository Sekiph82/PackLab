"""Free-space filter: synthetic cylinder on a mat, analytic depth maps, planted bleed.

Synthetic geometry only; passing proves the voting logic, not physical accuracy.
"""

from __future__ import annotations

import math

import numpy as np
import pytest

from packlab_core import free_space_filter as fs

RADIUS, HEIGHT, DISTANCE, FOCAL, SIZE = 30.0, 120.0, 300.0, 600.0, 400


def _camera(azimuth: float, elevation: float) -> tuple[np.ndarray, np.ndarray]:
    target = np.array([0.0, 0.0, HEIGHT / 2])
    direction = np.array(
        [
            math.cos(elevation) * math.cos(azimuth),
            math.cos(elevation) * math.sin(azimuth),
            math.sin(elevation),
        ]
    )
    center = target + DISTANCE * direction
    forward = -direction
    right = np.cross(forward, [0.0, 0.0, 1.0])
    right /= np.linalg.norm(right)
    down = np.cross(forward, right)
    return np.stack([right, down, forward]), center


def _depth(rotation: np.ndarray, center: np.ndarray) -> np.ndarray:
    """Ray-cast the capped cylinder and the z = 0 mat; depth along the optical axis."""
    v, u = np.mgrid[0:SIZE, 0:SIZE]
    rays = np.stack([(u - SIZE / 2) / FOCAL, (v - SIZE / 2) / FOCAL, np.ones_like(u, float)], -1)
    world = rays @ rotation  # camera -> world (rows of rotation are the camera axes)
    best = np.full(u.shape, np.inf)
    with np.errstate(divide="ignore", invalid="ignore"):
        a = world[..., 0] ** 2 + world[..., 1] ** 2
        b = 2 * (center[0] * world[..., 0] + center[1] * world[..., 1])
        c = center[0] ** 2 + center[1] ** 2 - RADIUS**2
        root = np.sqrt(b * b - 4 * a * c)
        for t in ((-b - root) / (2 * a), (-b + root) / (2 * a)):
            z = center[2] + t * world[..., 2]
            best = np.where((t > 0) & (z >= 0) & (z <= HEIGHT) & (t < best), t, best)
        for plane, limit in ((HEIGHT, RADIUS), (0.0, 200.0)):  # top cap, mat
            t = (plane - center[2]) / world[..., 2]
            x, y = center[0] + t * world[..., 0], center[1] + t * world[..., 1]
            best = np.where((t > 0) & (x * x + y * y <= limit**2) & (t < best), t, best)
    return np.where(np.isfinite(best), best, 0.0).astype(np.float32)


@pytest.fixture(scope="module")
def views() -> list[fs.DepthMap]:
    intrinsics = np.array([[FOCAL, 0, SIZE / 2], [0, FOCAL, SIZE / 2], [0, 0, 1.0]])
    out = []
    for ring in (10, 30, 50):
        for step in range(16):
            rotation, center = _camera(math.tau * step / 16, math.radians(ring))
            out.append(fs.DepthMap(intrinsics, rotation, center, _depth(rotation, center)))
    return out


def _ring(radius: float, count: int, rng: np.random.Generator) -> np.ndarray:
    angle = rng.uniform(0, math.tau, count)
    z = rng.uniform(8.0, HEIGHT - 8.0, count)
    return np.c_[radius * np.cos(angle), radius * np.sin(angle), z]


def test_bleed_outside_the_wall_goes_and_the_wall_stays(views) -> None:
    rng = np.random.default_rng(7)
    wall = _ring(RADIUS, 40000, rng) + rng.normal(0, 0.15, (40000, 3))
    top = np.c_[rng.uniform(-15, 15, (500, 2)), np.full(500, HEIGHT)]
    for offset in (2.0, 3.5, 6.0):
        bleed = _ring(RADIUS + offset, 600, rng)
        keep = fs.free_space_keep(np.r_[wall, top, bleed], views)
        assert keep[: len(wall)].mean() > 0.98, offset
        assert keep[len(wall) : len(wall) + len(top)].mean() > 0.98, offset
        assert keep[len(wall) + len(top) :].mean() < 0.05, offset


def test_real_features_seen_by_the_depth_maps_are_kept() -> None:
    """A lug is in the depth maps themselves, so no view sees through it."""
    intrinsics = np.array([[FOCAL, 0, SIZE / 2], [0, FOCAL, SIZE / 2], [0, 0, 1.0]])
    rng = np.random.default_rng(3)
    lug = np.c_[
        rng.uniform(RADIUS, RADIUS + 6, 400), rng.uniform(-5, 5, 400), rng.uniform(50, 70, 400)
    ]
    lug = lug[
        (lug[:, 0] > RADIUS + 5.5) | (np.abs(lug[:, 1]) > 4.5) | (np.abs(lug[:, 2] - 60) > 9.5)
    ]
    views = []
    for ring in (10, 30, 50):
        for step in range(16):
            rotation, center = _camera(math.tau * step / 16, math.radians(ring))
            depth = _depth(rotation, center)
            # splat the lug's surface into the depth map, as MVS would have measured it
            camera = (lug - center) @ rotation.T
            u = np.rint(FOCAL * camera[:, 0] / camera[:, 2] + SIZE / 2).astype(int)
            v = np.rint(FOCAL * camera[:, 1] / camera[:, 2] + SIZE / 2).astype(int)
            for du in (-1, 0, 1):
                for dv in (-1, 0, 1):
                    uu, vv = np.clip(u + du, 0, SIZE - 1), np.clip(v + dv, 0, SIZE - 1)
                    nearer = (depth[vv, uu] == 0) | (camera[:, 2] < depth[vv, uu])
                    depth[vv[nearer], uu[nearer]] = camera[nearer, 2]
            views.append(fs.DepthMap(intrinsics, rotation, center, depth))
    assert fs.free_space_keep(lug, views).mean() > 0.9


def test_points_without_any_depth_evidence_are_kept(views) -> None:
    far = np.array([[5000.0, 0.0, 50.0], [0.0, -5000.0, 10.0]])  # outside every image
    assert fs.free_space_keep(far, views).all()
    blank = [fs.DepthMap(v.intrinsics, v.rotation, v.center, np.zeros_like(v.depth)) for v in views]
    rng = np.random.default_rng(1)
    assert fs.free_space_keep(_ring(RADIUS + 5, 200, rng), blank).all()  # unknown never votes


def test_dmap_round_trip_and_bad_files(views, tmp_path) -> None:
    path = tmp_path / "depth0001.dmap"
    fs.write_dmap(path, views[0], image_size=(SIZE * 2, SIZE * 2))
    back = fs.read_dmap(path)
    assert np.allclose(back.intrinsics, views[0].intrinsics)
    assert np.allclose(back.rotation, views[0].rotation) and np.allclose(
        back.center, views[0].center
    )
    assert np.array_equal(back.depth, views[0].depth)
    path.write_bytes(b"not a depth map")
    with pytest.raises(fs.FreeSpaceFilterError):
        fs.read_dmap(path)
    path.write_bytes(path.read_bytes()[:3])
    with pytest.raises(fs.FreeSpaceFilterError):
        fs.read_dmap(path)


def _vote_views(through: int, agree: int, total: int = 16) -> tuple[np.ndarray, list[fs.DepthMap]]:
    """One point 200 units in front of ``total`` identical cameras: ``through`` maps see
    far past it, ``agree`` maps see it, the rest have no depth there."""
    intrinsics = np.array([[100.0, 0, 8], [0, 100.0, 8], [0, 0, 1.0]])
    point = np.array([[0.0, 0.0, 200.0]])
    maps = []
    for index in range(total):
        value = 400.0 if index < through else 200.0 if index < through + agree else 0.0
        maps.append(
            fs.DepthMap(intrinsics, np.eye(3), np.zeros(3), np.full((16, 16), value, np.float32))
        )
    return point, maps


@pytest.mark.parametrize(
    ("through", "agree", "kept"),
    [
        (3, 0, True),  # under MIN_THROUGH: too little evidence
        (4, 0, False),
        (4, 5, False),  # 4 >= 0.8 * 5
        (4, 6, True),  # outnumbered by agreeing views
        (8, 10, False),
        (8, 11, True),
    ],
)
def test_vote_thresholds_are_pinned(through, agree, kept) -> None:
    point, maps = _vote_views(through, agree, total=24)
    crowd = np.repeat(point, 99, axis=0) + [0.0, 0.0, 1e6]  # far points: keep the share small
    keep = fs.free_space_keep(np.r_[point, crowd], maps)
    assert bool(keep[0]) is kept and keep[1:].all()


def test_one_pixel_silhouette_misregistration_is_not_seen_through() -> None:
    """The wall's own depth is one pixel away: the 3 x 3 minimum stops the through vote."""
    intrinsics = np.array([[100.0, 0, 8], [0, 100.0, 8], [0, 0, 1.0]])
    depth = np.full((16, 16), 400.0, np.float32)
    depth[:, :8] = 200.0  # the surface ends at column 7; the point projects to column 8
    maps = [fs.DepthMap(intrinsics, np.eye(3), np.zeros(3), depth) for _ in range(16)]
    through, _agree = fs.free_space_votes(np.array([[0.0, 0.0, 200.0]]), maps)
    assert through[0] == 0
    clear = np.full((16, 16), 400.0, np.float32)
    through, _agree = fs.free_space_votes(
        np.array([[0.0, 0.0, 200.0]]),
        [fs.DepthMap(intrinsics, np.eye(3), np.zeros(3), clear)] * 16,
    )
    assert through[0] == 16


def test_refuses_to_carve_when_it_would_eat_the_surface_or_lacks_views(views) -> None:
    rng = np.random.default_rng(5)
    wall, bleed = _ring(RADIUS, 2000, rng), _ring(RADIUS + 4.0, 600, rng)
    cloud = np.r_[wall, bleed]  # 23 % would go: more than MAX_REMOVED_SHARE
    assert fs.free_space_keep(cloud, views).all()
    few = np.r_[_ring(RADIUS, 20000, rng), bleed[:100]]
    assert not fs.free_space_keep(few, views)[20000:].any()
    assert fs.free_space_keep(few, views[: fs.MIN_VIEWS - 1]).all()


def test_non_finite_points_and_depths_never_vote(views) -> None:
    bad = np.array([[np.nan, 0.0, 50.0], [np.inf, 0.0, 50.0], [RADIUS + 4.0, 0.0, 60.0]])
    with np.errstate(invalid="raise"):
        through, agree = fs.free_space_votes(bad, views)
    assert through[0] == through[1] == 0 and agree[0] == agree[1] == 0 and through[2] > 0
    infinite = [
        fs.DepthMap(v.intrinsics, v.rotation, v.center, np.full_like(v.depth, np.inf))
        for v in views
    ]
    through, agree = fs.free_space_votes(
        _ring(RADIUS + 4.0, 50, np.random.default_rng(2)), infinite
    )
    assert not through.any() and not agree.any()
