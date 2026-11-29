"""Photo surface of a combined part: viewer and Combine-part wiring, on SYNTHETIC data.

Flat-colour "photos" and tiny synthetic scans; no owner data and no metric claim.
"""

from __future__ import annotations

import math
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from PySide6.QtCore import QSize

o3d = pytest.importorskip("open3d")
cv2 = pytest.importorskip("cv2")

from tests.studio.test_project_parts import (  # noqa: E402, F401
    _build,
    _entry,
    _jar,
    _panel,
    _pump,
    app,
    project,
)

from packlab_core import free_space_filter as fs  # noqa: E402
from packlab_core import photo_surface as ps  # noqa: E402
from packlab_studio import model_viewer as mv  # noqa: E402
from packlab_studio.jobs import JobManager  # noqa: E402
from packlab_studio.project import ProjectError, ProjectManager  # noqa: E402
from packlab_studio.viewport import (  # noqa: E402
    PointCloudGeometry,
    SceneObjectKind,
    SurfacePointsGeometry,
    ViewportService,
    _facing_surface,
    load_geometry,
)
from packlab_studio.viewport_lod import LODPolicy, display_geometry  # noqa: E402

RED, GREEN = (220, 30, 30), (30, 220, 30)


def _slab(count: int = 20000, spacing: float = 1.0) -> ps.PhotoSurface:
    """Two parallel sheets 20 apart: the +z one red facing +z, the -z one green facing -z."""
    rng = np.random.default_rng(3)
    xy = rng.uniform(-50, 50, (count, 2))
    front = rng.random(count) < 0.5
    points = np.c_[xy, np.where(front, 10.0, -10.0)].astype(np.float32)
    normals = np.c_[np.zeros((count, 2)), np.where(front, 1.0, -1.0)].astype(np.float32)
    colors = np.where(front[:, None], RED, GREEN).astype(np.uint8)
    return ps.PhotoSurface(points, colors, normals, spacing)


def _colours(image) -> tuple[int, int]:
    width, height = image.width(), image.height()
    pixels = np.frombuffer(image.constBits(), np.uint32).reshape(height, -1)[:, :width]
    red = ((pixels >> 16) & 255 > 180) & ((pixels >> 8) & 255 < 80)
    green = ((pixels >> 16) & 255 < 80) & ((pixels >> 8) & 255 > 180)
    return int(red.sum()), int(green.sum())


def test_a_marked_ply_loads_as_arrays_and_an_unmarked_one_as_before(tmp_path) -> None:
    surface = _slab()
    path = tmp_path / "part-photo.ply"
    ps.write_ply(path, surface)
    geometry = load_geometry(path)
    assert isinstance(geometry, SurfacePointsGeometry) and not geometry.colors
    assert np.array_equal(np.asarray(geometry.points), surface.points)
    assert geometry.normals.shape == (20000, 3) and geometry.spacing == 1.0
    assert geometry.packed[0] == 0xFF000000 | int.from_bytes(bytes(surface.colors[0]), "big")
    assert geometry.bounds.center == pytest.approx((0, 0, 0), abs=1.0)
    # The same file without PackLab's mark is an ordinary coloured cloud.
    plain = tmp_path / "plain.ply"
    plain.write_bytes(
        path.read_bytes().replace(ps.PLY_MARK.encode(), b"some-other-comment-of-len-31!!!")
    )
    other = load_geometry(plain)
    assert type(other) is PointCloudGeometry and len(other.colors) == 20000


def test_the_far_side_never_shows_through_the_near_side(tmp_path) -> None:
    path = tmp_path / "part-photo.ply"
    ps.write_ply(path, _slab(count=3000, spacing=2.0))  # sparse: wide gaps on the near sheet
    service = ViewportService()
    service.add_geometry("model", SceneObjectKind.SCAN_MESH, load_geometry(path))
    for yaw, front in ((0.0, True), (180.0, False)):
        camera = replace(
            service.state.camera,
            target=(0.0, 0.0, 0.0),
            distance=260.0,
            yaw_degrees=yaw,
            pitch_degrees=0.0,
        )
        service.state = replace(
            service.state, camera=camera, grid_visible=False, axes_visible=False
        )
        red, green = _colours(service.render(QSize(400, 300)))
        seen, hidden = (red, green) if front else (green, red)
        assert seen > 5000 and hidden == 0, (yaw, red, green)


def test_a_frame_draws_only_as_many_samples_as_the_zoom_can_show(tmp_path) -> None:
    path = tmp_path / "part-photo.ply"
    ps.write_ply(path, _slab(count=200_000, spacing=0.2))
    geometry = load_geometry(path)
    assert isinstance(geometry, SurfacePointsGeometry)
    camera = ViewportService().state.camera
    size = QSize(800, 600)
    drawn = {}
    for distance in (2000.0, 500.0, 60.0):
        points, packed, splat = _facing_surface(geometry, replace(camera, distance=distance), size)
        assert len(points) == len(packed)
        drawn[distance] = (len(points), splat)
    assert drawn[2000.0][0] < drawn[500.0][0] < drawn[60.0][0]
    assert drawn[2000.0][0] < 5000  # far away: a thin leading part of the random order
    assert drawn[60.0][0] > 90_000  # close: every sample facing the viewer (half the slab)
    assert drawn[60.0][1] > drawn[2000.0][1] >= 1  # and wider splats to close the gaps
    # The Model Viewer never stride-decimates it and counts its memory by the array size.
    shown, plan = display_geometry(geometry, LODPolicy(display_budget=1000))
    assert shown is geometry and plan.stride == 1
    stat = path.stat()
    viewed, note = mv._display(str(path), stat.st_mtime_ns, stat.st_size)
    assert isinstance(viewed, SurfacePointsGeometry) and "200,000 photo-coloured" in note
    centre, radius = mv._fit_box([viewed])
    assert centre == pytest.approx((0, 0, 0), abs=2.0) and 60 < radius < 80


def _photo_build(root: Path, name: str, points: np.ndarray, colour) -> str:
    """A fake build with a dense cloud, eight depth maps without depth (glare) and photos."""
    digest = _build(root, name, points)
    outputs = root / "working" / "reconstruction" / name / "outputs"
    (outputs / "dense" / "images").mkdir(parents=True)
    focal, size, distance = 300.0, 200, 300.0
    intrinsics = np.array([[focal, 0, size / 2], [0, focal, size / 2], [0, 0, 1.0]])
    for index in range(8):
        azimuth, elevation = index * math.pi / 4, math.radians(25)
        direction = np.array(
            [
                math.cos(elevation) * math.cos(azimuth),
                math.cos(elevation) * math.sin(azimuth),
                math.sin(elevation),
            ]
        )
        forward = -direction
        right = np.cross(forward, [0.0, 0.0, 1.0])
        right /= np.linalg.norm(right)
        rotation = np.stack([right, np.cross(forward, right), forward])
        view = fs.DepthMap(
            intrinsics,
            rotation,
            np.array([0.0, 0.0, 40.0]) + distance * direction,
            np.zeros((size, size), np.float32),
            f"../dense/images/v{index}.png",
        )
        fs.write_dmap(outputs / "mvs" / f"depth{index:04d}.dmap", view)
        image = np.full((size, size, 3), colour[::-1], np.uint8)  # cv2 writes BGR
        assert cv2.imwrite(str(outputs / "dense" / "images" / f"v{index}.png"), image)
    return digest


def test_combine_writes_the_photo_surface_and_the_viewer_shows_it(app, project) -> None:  # noqa: F811
    rng = np.random.default_rng(2)
    root = project.layout.root
    entries = [
        _entry(_photo_build(root, "body-up", _jar(rng, False), RED), "body"),
        _entry(_photo_build(root, "body-flip", _jar(rng, True), GREEN), "body_flipped"),
    ]
    parts = root / "derived" / "parts"
    parts.mkdir(parents=True, exist_ok=True)
    stale = parts / "body-photo-0000000000000000.ply"
    stale.write_bytes(b"old")
    panel = _panel(project, entries)
    panel.tree.setCurrentItem(panel.items["body"])
    outcomes = []
    panel.combine_finished.connect(lambda part, outcome: outcomes.append((part, outcome)))
    panel.combine("body")
    _pump(app, lambda: outcomes, timeout=180.0)
    assert outcomes == [("body", "combined")], project.part_merges()
    record = project.part_merges()["body"]
    assert "photo_unavailable" not in record, record.get("photo_unavailable")
    assert record["photo_method"] == ps.METHOD and record["photo_views"] == 16
    assert record["photo_full_resolution_views"] == 0  # no originals beside these builds
    assert record["photo_status"] == "visual_only_not_a_measurement"
    state = panel.states["body"]
    assert state.photo == root / record["photo_artifact_path"] and state.photo.is_file()
    assert not stale.exists()  # display only and large: only the stored one is kept
    # The viewer is given the photo surface; measuring still gets the merged cloud.
    assert panel.selected_paths() == (state.photo,)
    assert panel.selected_cloud() == state.cloud != state.photo
    geometry = load_geometry(state.photo)
    assert isinstance(geometry, SurfacePointsGeometry)
    assert len(geometry.points) == record["photo_point_count"] > 50_000
    # The reference scan's photos are used wherever they show the surface.
    reference = RED if "-upright-" in record["reference_id"] else GREEN
    wanted = 0xFF000000 | (reference[0] << 16) | (reference[1] << 8) | reference[2]
    assert (geometry.packed == wanted).mean() > 0.6
    # In the merged part's own frame: the same extent as the merged cloud.
    cloud = np.asarray(o3d.io.read_point_cloud(str(state.cloud)).points)
    low, high = np.asarray(geometry.points).min(axis=0), np.asarray(geometry.points).max(axis=0)
    assert np.allclose(low, cloud.min(axis=0), atol=3.0), (low, cloud.min(axis=0))
    assert np.allclose(high, cloud.max(axis=0), atol=3.0), (high, cloud.max(axis=0))

    reopened = ProjectManager(job_manager=JobManager())
    reopened.open_project(root)
    again = _panel(reopened, entries)
    assert again.states["body"].photo == state.photo
    state.photo.write_bytes(state.photo.read_bytes()[:-27])  # changed on disk: not shown
    again.refresh()
    assert again.states["body"].status == "combined" and again.states["body"].photo is None
    state.photo.unlink()  # a lost photo surface only loses the picture, never the part
    again.refresh()
    assert again.states["body"].status == "combined" and again.states["body"].photo is None
    again.tree.setCurrentItem(again.items["body"])
    assert again.selected_paths() == (again.states["body"].cloud,)


def test_combine_without_depth_maps_still_combines_and_says_why(app, project) -> None:  # noqa: F811
    rng = np.random.default_rng(2)
    root = project.layout.root
    entries = [
        _entry(_build(root, "body-up", _jar(rng, False)), "body"),
        _entry(_build(root, "body-flip", _jar(rng, True)), "body_flipped"),
    ]
    panel = _panel(project, entries)
    outcomes = []
    panel.combine_finished.connect(lambda part, outcome: outcomes.append((part, outcome)))
    panel.combine("body")
    _pump(app, lambda: outcomes, timeout=180.0)
    assert outcomes == [("body", "combined")]
    record = project.part_merges()["body"]
    assert "depth maps" in record["photo_unavailable"] and "photo_artifact_path" not in record
    assert panel.states["body"].photo is None


def test_a_photo_path_outside_the_parts_folder_is_refused(project) -> None:  # noqa: F811
    record = {"part": "body", "status": "combined", "artifact_path": None}
    for bad in ("derived/parts/../x.ply", "C:/x/body-photo-0123456789abcdef.ply", 7):
        with pytest.raises(ProjectError):
            project.record_part_merge("body", {**record, "photo_artifact_path": bad})
    project.record_part_merge(
        "body", {**record, "photo_artifact_path": "derived/parts/body-photo-0123456789abcdef.ply"}
    )


def test_surface_geometries_compare_by_identity_and_odd_spacings_are_not_surfaces(tmp_path) -> None:
    path = tmp_path / "part-photo.ply"
    ps.write_ply(path, _slab(count=500))
    first, second = load_geometry(path), load_geometry(path)
    assert first == first and first != second and hash(first) != hash(second)
    data = path.read_bytes()
    for spacing in (b"0.000000", b"1e300000", b"nan00000", b"-1.00000"):
        odd = tmp_path / "odd.ply"
        odd.write_bytes(data.replace(b"spacing 1.000000", b"spacing " + spacing))
        assert type(load_geometry(odd)) is PointCloudGeometry, spacing
