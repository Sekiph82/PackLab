"""The Studio viewport shows a proper (never mirrored) view of right-handed models.

Root cause fixed here: the view transform used depth = distance + z, a left-handed
X-right/Y-up/Z-into-screen frame, so the near side won occlusion while the layout was
that of the far side and label text read mirrored. A chiral "F" on a z-up cylinder wall,
readable from outside, must read F (not a mirrored F) through the real adapter.
"""

from __future__ import annotations

import math

import numpy as np
import pytest
from PySide6.QtCore import QSize

from packlab_studio.labels_view import _display as labels_display
from packlab_studio.measure_view import _display as measure_display
from packlab_studio.viewport import (
    MeshGeometry,
    PointCloudGeometry,
    QtRasterViewportAdapter,
    SceneObjectKind,
    ViewportCamera,
    ViewportRenderMode,
    ViewportService,
    _view,
)

_F = ("XXXXX", "X....", "X....", "XXXX.", "X....", "X....", "X....")
_CELL, _RADIUS, _HEIGHT = 3.0, 30.0, 60.0  # mm, z-up model frame
_RED, _WALL = (255, 0, 0), (90, 90, 90)


def _f_cylinder(centre: float) -> tuple[np.ndarray, list[tuple[int, int, int]]]:
    """Open wall points (z-up mm), an F readable from outside centred at azimuth ``centre``."""
    step = 0.4
    theta = np.arange(0, 2 * math.pi, step / _RADIUS)
    z = np.arange(0, _HEIGHT, step)
    tt, zz = (item.ravel() for item in np.meshgrid(theta, z))
    points = np.column_stack([_RADIUS * np.cos(tt), _RADIUS * np.sin(tt), zz])
    red = np.zeros(len(points), bool)
    # Seen from outside with +Z up, increasing azimuth runs to the viewer's right.
    u = (tt - centre + math.pi) % (2 * math.pi) - math.pi
    col = np.floor(u * _RADIUS / _CELL + 2.5).astype(int)
    row = np.floor((3.5 * _CELL - (zz - _HEIGHT / 2)) / _CELL).astype(int)
    inside = (col >= 0) & (col < 5) & (row >= 0) & (row < 7)
    glyph = np.array([[c == "X" for c in line] for line in _F])
    red[inside] = glyph[row[inside], col[inside]]
    return points, [_RED if item else _WALL for item in red]


def _render(points: np.ndarray, colors, camera: ViewportCamera, size: int = 360) -> np.ndarray:
    service = ViewportService(QtRasterViewportAdapter())
    service.add_geometry(
        "scan", SceneObjectKind.SCAN_MESH, PointCloudGeometry(measure_display(points), colors)
    )
    service.state = service._state(camera=camera, grid_visible=False, axes_visible=False)
    image = service.render(QSize(size, size))
    raw = np.frombuffer(image.constBits(), np.uint8).reshape(size, image.bytesPerLine())
    return raw[:, : size * 4].reshape(size, size, 4)[:, :, 2::-1].copy()  # BGRA -> RGB, owned


def _reads_f(rgb: np.ndarray) -> tuple[bool, bool]:
    """(not mirrored, upright): the F's ink sits left of and above its box centre.

    Glyph cells put the ink centroid at column 1.14 of 0..4 and row 2.14 of 0..6; a
    mirrored F has it right of centre, an upside-down F below centre.
    """
    ys, xs = np.nonzero((rgb[:, :, 0] > 200) & (rgb[:, :, 1] < 60) & (rgb[:, :, 2] < 60))
    assert len(xs) > 200, "the F is not visible"
    return bool(xs.mean() < (xs.min() + xs.max()) / 2), bool(ys.mean() < (ys.min() + ys.max()) / 2)


_VIEWS = [(yaw, pitch) for yaw in (0, 30, -30, 150, 180, 210) for pitch in (-30, 0, 20)]


# Pitch 45 only head-on: off-axis it shears the glyph past what the ink-centroid test reads.
@pytest.mark.parametrize(("yaw", "pitch"), [*_VIEWS, (0, 45), (180, 45)])
def test_label_text_on_a_z_up_scan_reads_unmirrored_and_upright(yaw, pitch) -> None:
    # Only the camera-facing side carries the F: a view that shows the far side shows no
    # F at all, and the open bottom cannot leak the inside of a second, mirrored F.
    points, colors = _f_cylinder(math.pi / 2 if abs(yaw) < 90 else -math.pi / 2)
    target = (0.0, _HEIGHT / 2, 0.0)  # cylinder centre after z-up -> y-up
    camera = ViewportCamera(target, 130.0, yaw, pitch)
    assert _reads_f(_render(points, colors, camera)) == (True, True)


def test_default_camera_faces_the_front_and_reads_it() -> None:
    points, colors = _f_cylinder(math.pi / 2)  # on the +Y front (FRONT_AXIS)
    camera = ViewportCamera().fit(
        PointCloudGeometry(measure_display(points)).bounds
    )  # default yaw/pitch, as Measure & Design and the Labels preview open
    assert _reads_f(_render(points, colors, camera)) == (True, True)


@pytest.mark.parametrize("display", [measure_display, labels_display])
def test_z_up_to_y_up_display_mapping_is_a_proper_rotation(display) -> None:
    basis = np.array(display(np.eye(3)))
    assert np.allclose(basis @ basis.T, np.eye(3))
    assert np.linalg.det(basis) == pytest.approx(1.0)
    assert tuple(basis[2]) == (0.0, 1.0, 0.0)  # model +Z up stays viewer up


@pytest.mark.parametrize(("yaw", "pitch"), [(0, 20), (37, -12), (-140, 63), (200, 0)])
def test_view_transform_is_right_handed_with_z_toward_the_viewer(yaw, pitch) -> None:
    camera = ViewportCamera((3.0, -2.0, 5.0), 80.0, yaw, pitch)
    origin = np.array(_view(*camera.target, camera))
    axes = [np.array(_view(*(np.array(camera.target) + e), camera)) - origin for e in np.eye(3)]
    # Columns: screen right, screen up, toward the viewer (= minus depth).
    jacobian = np.array([[a[0], a[1], -a[2]] for a in axes]).T
    assert np.allclose(jacobian @ jacobian.T, np.eye(3))
    assert np.linalg.det(jacobian) == pytest.approx(1.0)  # x * y = z toward the viewer


def test_near_surface_wins_in_splats_and_shaded_meshes() -> None:
    camera = ViewportCamera((0.0, 0.0, 0.0), 100.0, 0.0, 0.0)
    size = QSize(200, 200)
    adapter = QtRasterViewportAdapter()
    service = ViewportService(adapter)
    near, far = (0.0, 0.0, 10.0), (0.0, 0.0, -10.0)  # +Z is toward the viewer
    service.add_geometry(
        "cloud",
        SceneObjectKind.SCAN_MESH,
        PointCloudGeometry((near, far), ((0, 255, 0), (255, 0, 0))),
    )
    service.state = service._state(camera=camera, grid_visible=False, axes_visible=False)
    image = service.render(size)
    assert image.pixelColor(100, 100).getRgb()[:3] == (0, 255, 0)

    # Flat near quad (full shade) in front of a tilted far quad (darker shade).
    square = [(-20.0, -20.0), (20.0, -20.0), (20.0, 20.0), (-20.0, 20.0)]
    vertices = [(x, y, 10.0) for x, y in square] + [(x, y, -30.0 + 0.8 * x) for x, y in square]
    triangles = ((0, 1, 2), (0, 2, 3), (4, 5, 6), (4, 6, 7))
    mesh_service = ViewportService(adapter)
    mesh_service.add_geometry("mesh", SceneObjectKind.SCAN_MESH, MeshGeometry(vertices, triangles))
    mesh_service.state = mesh_service._state(
        camera=camera,
        grid_visible=False,
        axes_visible=False,
        render_mode=ViewportRenderMode.SHADED,
    )
    centre = mesh_service.render(size).pixelColor(100, 100)
    assert centre.getRgb()[:3] == (0x4C, 0xC9, 0xF0)  # unlit-darkened only if the far quad won


@pytest.mark.parametrize(("yaw", "pitch"), [(0, 20), (25, -15), (-60, 40), (180, 5)])
def test_every_draw_path_projects_a_point_to_the_same_pixel(yaw, pitch) -> None:
    camera = ViewportCamera((1.0, 2.0, 3.0), 90.0, yaw, pitch, 4.0, -3.0)
    size = QSize(240, 180)
    adapter = QtRasterViewportAdapter()
    point = (6.0, 9.0, -4.0)
    expected = adapter._project(point, camera, size)
    assert expected is not None
    service = ViewportService(adapter)
    service.add_geometry(
        "cloud", SceneObjectKind.SCAN_MESH, PointCloudGeometry((point,), ((0, 255, 0),))
    )
    service.state = service._state(
        camera=camera, grid_visible=False, axes_visible=False, point_size=1
    )
    image = service.render(size)
    x, y = round(expected.x()), round(expected.y())
    assert image.pixelColor(x, y).getRgb()[:3] == (0, 255, 0)


def test_orbit_drag_moves_the_visible_surface_with_the_mouse_and_keeps_up_up() -> None:
    adapter = QtRasterViewportAdapter()
    size = QSize(400, 400)
    camera = ViewportCamera((0.0, 0.0, 0.0), 100.0, 0.0, 20.0)
    near = (0.0, 0.0, 30.0)  # surface facing the default camera
    start = adapter._project(near, camera, size)
    right = adapter._project(near, camera.orbit(10.0, 0.0), size)  # drag right: +yaw
    down = adapter._project(near, camera.orbit(0.0, 10.0), size)  # drag down: +pitch
    assert start is not None and right is not None and down is not None
    assert right.x() > start.x()
    assert down.y() > start.y()
    for pitch in (-60.0, 0.0, 60.0):
        tilted = ViewportCamera((0.0, 0.0, 0.0), 100.0, 33.0, pitch)
        top = adapter._project((0.0, 10.0, 0.0), tilted, size)
        assert top is not None and top.y() < size.height() / 2
