"""load_model cleans a build's dense cloud with the build's own depth maps (synthetic)."""

from __future__ import annotations

import numpy as np
import pytest

pytest.importorskip("open3d")

from tests.core.test_free_space_filter import RADIUS, _ring, views  # noqa: E402,F401

from packlab_core import free_space_filter as fs  # noqa: E402
from packlab_studio import measure_design as md  # noqa: E402


def _write_cloud(path, points) -> None:
    import open3d as o3d

    cloud = o3d.geometry.PointCloud(o3d.utility.Vector3dVector(points))
    cloud.colors = o3d.utility.Vector3dVector(np.full((len(points), 3), 0.5))
    assert o3d.io.write_point_cloud(str(path), cloud)


def test_dense_cloud_loses_its_bleed_once_and_caches_the_mask(views, tmp_path) -> None:  # noqa: F811
    rng = np.random.default_rng(11)
    wall, bleed = _ring(RADIUS, 30000, rng), _ring(RADIUS + 4.0, 400, rng)
    mvs = tmp_path / "outputs" / "mvs"
    mvs.mkdir(parents=True)
    _write_cloud(mvs / "scene_dense.ply", np.r_[wall, bleed])
    plain = md.load_model(mvs / "scene_dense.ply")  # no depth maps: cloud as built
    assert plain.free_space_removed == 0 and len(plain.points) == 30400
    assert plain.free_space_method is None

    for index, view in enumerate(views):
        fs.write_dmap(mvs / f"depth{index:04d}.dmap", view)
    cleaned = md.load_model(mvs / "scene_dense.ply")
    assert cleaned.sha256 == plain.sha256  # the file is untouched
    assert 380 <= cleaned.free_space_removed <= 460
    assert len(cleaned.points) == 30400 - cleaned.free_space_removed
    assert cleaned.free_space_method == fs.METHOD
    assert cleaned.colors is not None and len(cleaned.colors) == len(cleaned.points)
    assert np.linalg.norm(cleaned.points[:, :2], axis=1).max() < RADIUS + 1.0
    caches = list(mvs.glob(f"scene_dense.{fs.METHOD}.*.npy"))
    assert len(caches) == 1

    # A damaged cache is a miss, never an error or a silently shorter cloud.
    good = caches[0].read_bytes()
    for payload in (b"", b"garbage", good[: len(good) // 2]):
        caches[0].write_bytes(payload)
        again = md.load_model(mvs / "scene_dense.ply")
        assert np.array_equal(again.points, cleaned.points), payload[:8]
        assert caches[0].read_bytes() == good  # rewritten whole
    for wrong in (np.full(10, 255, np.uint8), np.ones(-(-30400 // 8), np.float32)):
        np.save(caches[0], wrong)
        again = md.load_model(mvs / "scene_dense.ply")
        assert np.array_equal(again.points, cleaned.points)
    assert not list(mvs.glob("*.tmp"))

    for item in mvs.glob("depth*.dmap"):  # cached mask: same result without re-voting
        item.write_bytes(b"gone")
    again = md.load_model(mvs / "scene_dense.ply")
    assert np.array_equal(again.points, cleaned.points)

    other = tmp_path / "elsewhere.ply"  # not a build's dense cloud: never filtered
    _write_cloud(other, np.r_[wall, bleed])
    assert md.load_model(other).free_space_removed == 0


def test_a_second_writer_of_the_cache_is_not_an_error(views, tmp_path, monkeypatch) -> None:  # noqa: F811
    """Two threads first-loading one build: a busy temporary file must not fail the load."""
    import os

    rng = np.random.default_rng(13)
    mvs = tmp_path / "outputs" / "mvs"
    mvs.mkdir(parents=True)
    _write_cloud(
        mvs / "scene_dense.ply", np.r_[_ring(RADIUS, 30000, rng), _ring(RADIUS + 4, 300, rng)]
    )
    for index, view in enumerate(views):
        fs.write_dmap(mvs / f"depth{index:04d}.dmap", view)

    def busy(_source, _target):
        raise PermissionError(32, "the file is being used by another process")

    def stuck(self, missing_ok=False):
        raise PermissionError(32, "the file is being used by another process")

    monkeypatch.setattr(os, "replace", busy)
    monkeypatch.setattr(type(mvs), "unlink", stuck)
    model = md.load_model(mvs / "scene_dense.ply")  # must not raise
    assert 280 <= model.free_space_removed <= 340
