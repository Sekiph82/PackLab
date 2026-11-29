"""Overlap between separate scene objects is decided by depth, never by object order.

Root cause fixed here: the renderer drew each object in turn, so a later point cloud
(``body-label-1``) painted over a nearer earlier one and label points always painted over
the body mesh. A label on the back of the jar then showed through the front, mirrored.
"""

from __future__ import annotations

import math

import numpy as np
import pytest
from PySide6.QtCore import QSize

from packlab_core.visual_reference import (
    ConditioningInput,
    VisualReferenceProvenance,
    VisualReferenceRecord,
)
from packlab_studio.app import create_application
from packlab_studio.viewport import (
    MeshGeometry,
    PointCloudGeometry,
    QtRasterViewportAdapter,
    SceneObjectKind,
    ViewportCamera,
    ViewportRenderMode,
    ViewportService,
)

_GREEN, _RED = (0, 255, 0), (255, 0, 0)
_CAMERA = ViewportCamera((0.0, 0.0, 0.0), 200.0, 0.0, 0.0)  # looking down -Z, +Z near
_SIZE = QSize(200, 200)


def _square(z: float, half: float = 15.0, step: float = 0.5) -> tuple:
    grid = np.arange(-half, half + step, step)
    xs, ys = (item.ravel() for item in np.meshgrid(grid, grid))
    return tuple(map(tuple, np.column_stack([xs, ys, np.full(len(xs), z)]).tolist()))


def _service(objects, **state) -> ViewportService:
    service = ViewportService(QtRasterViewportAdapter())
    for object_id, kind, geometry in objects:
        service.add_geometry(object_id, kind, geometry)
    service.state = service._state(camera=_CAMERA, grid_visible=False, axes_visible=False)
    service.state = service._state(**state)
    return service


def _rgb(service: ViewportService, x: int = 100, y: int = 100) -> tuple[int, int, int]:
    return service.render(_SIZE).pixelColor(x, y).getRgb()[:3]


@pytest.mark.parametrize("near_first", [True, False])
def test_the_near_cloud_wins_in_either_object_order(near_first) -> None:
    near = PointCloudGeometry(_square(10.0), (_GREEN,) * len(_square(10.0)))
    far = PointCloudGeometry(_square(-10.0), (_RED,) * len(_square(-10.0)))
    # Object IDs sort the draw order; swap which one is drawn first.
    ids = ("body-label-0", "body-label-1") if near_first else ("body-label-1", "body-label-0")
    service = _service(
        [(ids[0], SceneObjectKind.LABEL, near), (ids[1], SceneObjectKind.LABEL, far)]
    )
    assert _rgb(service) == _GREEN


def _jar(radius: float = 40.0, height: float = 80.0, segments: int = 64) -> MeshGeometry:
    """Closed-wall y-up cylinder about the origin, as the Labels Assembled body."""
    theta = np.linspace(0, 2 * math.pi, segments, endpoint=False)
    vertices = [
        (radius * math.cos(a), y, radius * math.sin(a))
        for y in (-height / 2, height / 2)
        for a in theta
    ]
    triangles = []
    for i in range(segments):
        j = (i + 1) % segments
        triangles += [(i, j, segments + j), (i, segments + j, segments + i)]
    return MeshGeometry(tuple(vertices), tuple(triangles))


def _label(z_sign: float, color, radius: float = 40.0) -> PointCloudGeometry:
    """A patch of label points lying on the jar wall at +Z (front) or -Z (back)."""
    theta = np.linspace(-0.3, 0.3, 40) + (math.pi / 2 if z_sign > 0 else -math.pi / 2)
    tt, yy = (item.ravel() for item in np.meshgrid(theta, np.linspace(-15, 15, 40)))
    points = np.column_stack([radius * np.cos(tt), yy, radius * np.sin(tt)])
    return PointCloudGeometry(tuple(map(tuple, points.tolist())), (color,) * len(points))


@pytest.mark.parametrize("mode", [ViewportRenderMode.SOLID, ViewportRenderMode.SHADED])
def test_a_back_label_is_hidden_by_the_jar_and_a_front_label_shows(mode) -> None:
    body = ("body", SceneObjectKind.DESIGN_MODEL, _jar())
    back = _service(
        [body, ("body-label-0", SceneObjectKind.LABEL, _label(-1, _RED))], render_mode=mode
    )
    assert _RED not in {_rgb(back, x, y) for x in range(80, 121, 5) for y in range(85, 116, 5)}
    front = _service(
        [body, ("body-label-0", SceneObjectKind.LABEL, _label(1, _GREEN))], render_mode=mode
    )
    assert _rgb(front) == _GREEN
    # Both at once, label IDs in either order: the front one is what the viewer sees.
    both = _service(
        [
            body,
            ("body-label-0", SceneObjectKind.LABEL, _label(-1, _RED)),
            ("body-label-1", SceneObjectKind.LABEL, _label(1, _GREEN)),
        ],
        render_mode=mode,
    )
    assert _rgb(both) == _GREEN


def test_wireframe_mesh_does_not_hide_points() -> None:
    service = _service(
        [
            ("body", SceneObjectKind.DESIGN_MODEL, _jar()),
            ("body-label-0", SceneObjectKind.LABEL, _label(-1, _RED)),
        ],
        render_mode=ViewportRenderMode.WIREFRAME,
    )
    assert _RED in {_rgb(service, x, y) for x in range(90, 111, 2) for y in range(90, 111, 2)}


def test_overlays_stay_on_top_and_axes_stay_underneath() -> None:
    create_application(["packlab-viewport-depth-test"])  # the banner draws text
    # A near cloud and a mesh cover the AI-reference banner corner; the banner still wins.
    provenance = VisualReferenceProvenance.create(
        generator="adapter/example",
        model="example-model",
        checkpoint="example-checkpoint",
        version="1.2.3",
        conditioning=(ConditioningInput("1" * 64),),
        seed=0,
        settings={"quality": "preview"},
    )
    record = VisualReferenceRecord("generated-reference", "2" * 64, provenance)
    wall = PointCloudGeometry(_square(10.0, half=200.0, step=1.0))
    service = _service([("body", SceneObjectKind.DESIGN_MODEL, _jar(radius=300.0))])
    service.add_visual_reference(record, wall)
    service.state = service._state(camera=_CAMERA, grid_visible=False, axes_visible=False)
    assert _rgb(service, 180, 12) == (0xFF, 0xD1, 0x66)  # banner fill, clear of its text
    assert _rgb(service) == (0x4C, 0xC9, 0xF0)  # the cloud, outside the banner

    # Axes keep their old place under geometry and still draw where the view is empty.
    axes = ViewportService(QtRasterViewportAdapter())
    axes.state = axes._state(camera=ViewportCamera(), grid_visible=False, axes_visible=True)
    image = axes.render(_SIZE)
    colors = {image.pixelColor(x, y).getRgb()[:3] for x in range(200) for y in range(200)}
    assert any(r > 200 and g < 120 for r, g, _b in colors)  # the red X axis


def test_selection_highlight_still_recolours_the_selected_cloud() -> None:
    cloud = PointCloudGeometry(_square(10.0))
    service = _service([("scan", SceneObjectKind.SCAN_MESH, cloud)])
    assert _rgb(service) == (0x4C, 0xC9, 0xF0)
    service.select("scan")
    assert _rgb(service) == (0xFF, 0xD1, 0x66)  # cached arrays must not pin the old colour
