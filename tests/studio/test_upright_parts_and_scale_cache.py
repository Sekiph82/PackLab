"""Part files are shown standing up, and the mat-marker scale of a scan is computed once.

Synthetic data only; no metric claim.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from packlab_core import photo_surface as ps
from packlab_studio import measure_design as md
from packlab_studio import model_viewer as mv
from packlab_studio import project_parts as pp
from packlab_studio.viewport import MeshGeometry, PointCloudGeometry, SurfacePointsGeometry


def _ascii_cloud(path: Path, points: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    header = (
        f"ply\nformat ascii 1.0\nelement vertex {len(points)}\n"
        "property float x\nproperty float y\nproperty float z\nend_header\n"
    )
    path.write_text(header + "".join(f"{x} {y} {z}\n" for x, y, z in points), encoding="ascii")


def _shown(path: Path):
    stat = path.stat()
    return mv._display(str(path), stat.st_mtime_ns, stat.st_size)


def test_a_part_file_is_shown_standing_up_and_any_other_file_as_stored(tmp_path) -> None:
    mv.clear_cache()
    rng = np.random.default_rng(1)
    # A "bottle": 20 wide in x, 10 deep in y, 100 tall along Z (the mat frame's up).
    points = rng.uniform((1, 2, 0), (21, 12, 100), (500, 3)).round(3)
    part = tmp_path / "derived" / "parts" / "body-0123456789abcdef.ply"
    other = tmp_path / "elsewhere" / "scene_dense.ply"
    _ascii_cloud(part, points)
    _ascii_cloud(other, points)
    geometry, note = _shown(part)
    assert isinstance(geometry, PointCloudGeometry) and "shown upright" in note
    shown = np.asarray(geometry.points)
    assert np.allclose(shown, np.c_[-points[:, 0], points[:, 2], points[:, 1]], atol=1e-5)
    assert np.ptp(shown[:, 1]) > 90  # tall along the viewer's up axis
    stored, plain = _shown(other)
    assert "shown upright" not in plain
    assert np.allclose(np.asarray(stored.points), points, atol=1e-5)
    # A rotation, not a mirror: the turn keeps handedness (print must not read reversed).
    turn = mv._turned(np.eye(3))
    assert np.linalg.det(turn) == pytest.approx(1.0)


def test_a_photo_surface_part_turns_its_normals_with_its_points(tmp_path) -> None:
    mv.clear_cache()
    points = np.array([[1, 2, 3], [4, 5, 6]], np.float32)
    normals = np.array([[0, 0, 1], [0, 1, 0]], np.float32)
    colors = np.array([[10, 20, 30], [40, 50, 60]], np.uint8)
    path = tmp_path / "derived" / "parts" / "body-photo-0123456789abcdef.ply"
    path.parent.mkdir(parents=True)
    ps.write_ply(path, ps.PhotoSurface(points, colors, normals, 0.5))
    geometry, note = _shown(path)
    assert isinstance(geometry, SurfacePointsGeometry) and "shown upright" in note
    assert np.array_equal(np.asarray(geometry.points), [[-1, 3, 2], [-4, 6, 5]])
    assert np.array_equal(geometry.normals, [[0, 1, 0], [0, 0, 1]])  # Z up -> viewer up
    assert geometry.spacing == 0.5 and len(geometry.packed) == 2


def test_a_part_mesh_is_turned_too() -> None:
    mesh = MeshGeometry(((0, 0, 0), (1, 0, 0), (0, 0, 5)), ((0, 1, 2),), ((0, 0, 1),) * 3)
    turned = mv._upright(mesh)
    assert isinstance(turned, MeshGeometry) and turned.triangles == mesh.triangles
    assert turned.vertices == ((0, 0, 0), (-1, 0, 0), (0, 5, 0))
    assert turned.normals == ((0, 1, 0),) * 3


@pytest.fixture
def scan(tmp_path, monkeypatch):
    """A fake build whose marker scale is "computed" by a counted stub."""
    mvs = tmp_path / "outputs" / "mvs"
    sparse = tmp_path / "outputs" / "dense" / "sparse"
    mvs.mkdir(parents=True)
    sparse.mkdir(parents=True)
    (sparse / "images.bin").write_bytes(b"cameras-v1")
    calls = []

    def estimate(model, _isolation, _cameras, _images, revision):
        calls.append(revision)
        return SimpleNamespace(mm_per_unit=128.25, source="mat_markers", uncertainty=0.75)

    monkeypatch.setattr(md, "find_colmap_workspace", lambda _path: (tmp_path, sparse))
    monkeypatch.setattr(md, "read_colmap_cameras", lambda _sparse: ())
    monkeypatch.setattr(md, "isolate_object", lambda _model, _cameras: None)
    monkeypatch.setattr(md, "estimate_marker_scale", estimate)

    def model(sha: str = "a" * 64, count: int = 100, method: str | None = None):
        return SimpleNamespace(
            path=mvs / "scene_dense.ply",
            sha256=sha,
            points=np.zeros((count, 3)),
            free_space_method=method,
        )

    return SimpleNamespace(model=model, calls=calls, mvs=mvs, sparse=sparse)


def test_marker_scale_is_computed_once_per_scan_and_reused(scan) -> None:
    first = pp.marker_scale(scan.model())
    assert first == (128.25, "mat_markers", 0.75) and len(scan.calls) == 1
    assert pp.marker_scale(scan.model()) == first and len(scan.calls) == 1  # from the cache
    assert [type(value) for value in first] == [float, str, float]
    cached = list(scan.mvs.glob("scene_dense.marker_scale.*.json"))
    assert len(cached) == 1 and not list(scan.mvs.glob("*.tmp"))


def test_marker_scale_is_recomputed_when_anything_it_depends_on_changes(scan) -> None:
    pp.marker_scale(scan.model())
    pp.marker_scale(scan.model(sha="b" * 64))  # another cloud
    pp.marker_scale(scan.model(count=99))  # another set of loaded points
    pp.marker_scale(scan.model(method="filter-v2"))  # another free-space filter
    assert len(scan.calls) == 4
    (scan.sparse / "images.bin").write_bytes(b"cameras-v2")  # another camera solution
    pp.marker_scale(scan.model())
    assert len(scan.calls) == 5 and scan.calls[-1] != scan.calls[0]


@pytest.mark.parametrize(
    "content",
    [
        "not json",
        "{}",
        '{"mm_per_unit": "128", "source": "mat_markers", "uncertainty": 0.75}',
        '{"mm_per_unit": -1.0, "source": "mat_markers", "uncertainty": 0.75}',
        '{"mm_per_unit": NaN, "source": "mat_markers", "uncertainty": 0.75}',
        '{"mm_per_unit": 128.25, "source": 7, "uncertainty": 0.75}',
        '{"mm_per_unit": 128.25, "source": "mat_markers", "uncertainty": -0.75}',
        '{"mm_per_unit": 128.25, "source": "mat_markers", "uncertainty": 500.0}',
        '{"mm_per_unit": 1e300, "source": "mat_markers", "uncertainty": 0.75}',
        '{"mm_per_unit": 128, "source": "mat_markers", "uncertainty": 0.75}',
        '{"mm_per_unit": true, "source": "mat_markers", "uncertainty": 0.75}',
        "[1, 2, 3]",
    ],
)
def test_a_cache_that_cannot_be_trusted_is_ignored_and_replaced(scan, content) -> None:
    pp.marker_scale(scan.model())
    (cache,) = scan.mvs.glob("scene_dense.marker_scale.*.json")
    cache.write_text(content, encoding="utf-8")
    assert pp.marker_scale(scan.model()) == (128.25, "mat_markers", 0.75)
    assert len(scan.calls) == 2
    assert pp.marker_scale(scan.model()) == (128.25, "mat_markers", 0.75)
    assert len(scan.calls) == 2  # rewritten: trusted again


def test_a_folder_that_cannot_be_written_still_gives_the_scale(scan, monkeypatch) -> None:
    import os

    def refuse(_source, _target):
        raise PermissionError(13, "read-only")

    monkeypatch.setattr(os, "replace", refuse)
    assert pp.marker_scale(scan.model()) == (128.25, "mat_markers", 0.75)
    assert pp.marker_scale(scan.model()) == (128.25, "mat_markers", 0.75)
    assert len(scan.calls) == 2 and not list(scan.mvs.glob("*.tmp"))


def test_the_cache_key_follows_the_mat_constants_and_the_detector(scan, monkeypatch) -> None:
    pp.marker_scale(scan.model())
    monkeypatch.setattr(md, "CORNER_PIXEL_SIGMA", md.CORNER_PIXEL_SIGMA + 0.25)
    pp.marker_scale(scan.model())
    monkeypatch.setattr(pp, "_cv2_version", lambda: "another-opencv")
    pp.marker_scale(scan.model())
    monkeypatch.setattr(pp, "MARKER_SCALE_CACHE", "marker_scale_cache_next")
    pp.marker_scale(scan.model())
    assert len(scan.calls) == 4


def test_a_coloured_part_cloud_keeps_its_colours_when_turned() -> None:
    from packlab_studio.viewport import PointCloudGeometry as Cloud

    cloud = Cloud(((1.0, 2.0, 3.0), (4.0, 5.0, 6.0)), ((1, 2, 3), (4, 5, 6)))
    turned = mv._upright(cloud)
    assert turned.points == ((-1.0, 3.0, 2.0), (-4.0, 6.0, 5.0))
    assert turned.colors == cloud.colors
