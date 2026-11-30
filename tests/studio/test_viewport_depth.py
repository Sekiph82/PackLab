"""Overlap between separate scene objects is decided by depth, never by object order.

Root cause fixed here: the renderer drew each object in turn, so a later point cloud
(``body-label-1``) painted over a nearer earlier one and label points always painted over
the body mesh. A label on the back of the jar then showed through the front, mirrored.
"""

from __future__ import annotations

import math

import numpy as np
import pytest
from PySide6.QtCore import QBuffer, QIODevice, QSize
from PySide6.QtGui import QColor, QImage

from packlab_core.label_zone import LabelZoneBoundary, LabelZoneKind
from packlab_core.visual_reference import (
    ConditioningInput,
    VisualReferenceProvenance,
    VisualReferenceRecord,
)
from packlab_studio import viewport
from packlab_studio.app import create_application
from packlab_studio.design_workbench import (
    DesignWorkbench,
    label_preview_points,
    nominal_jar_design_document,
)
from packlab_studio.labels_view import _display as labels_display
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


def test_every_pixel_of_a_near_splat_stays_in_front_of_the_points_behind_it() -> None:
    """A wide splat is written pixel by pixel in passes; a farther point's later pass used
    to paint over what a nearer point drew earlier, so a thinned surface showed whatever
    lay behind it as speckle (the cap ring of a photo-coloured bottle at fit zoom)."""
    far = PointCloudGeometry(_square(-10.0), (_RED,) * len(_square(-10.0)))
    near = PointCloudGeometry(((0.0, 0.0, 10.0),), (_GREEN,))
    service = _service(
        [("a", SceneObjectKind.LABEL, near), ("b", SceneObjectKind.LABEL, far)], point_size=3
    )
    image = service.render(_SIZE)
    block = {
        (x, y): image.pixelColor(x, y).getRgb()[:3] for x in (99, 100, 101) for y in (99, 100, 101)
    }
    assert set(block.values()) == {_GREEN}, block
    assert image.pixelColor(104, 100).getRgb()[:3] == _RED  # beside it the far sheet shows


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


def test_a_back_label_is_hidden_by_the_opaque_jar_and_a_front_label_shows() -> None:
    mode = ViewportRenderMode.SHADED  # opaque: the mode Labels > Assembled renders in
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


@pytest.mark.parametrize(
    "mode", [ViewportRenderMode.SOLID, ViewportRenderMode.NORMALS, ViewportRenderMode.WIREFRAME]
)
def test_see_through_meshes_do_not_hide_points(mode) -> None:
    service = _service(
        [
            ("body", SceneObjectKind.DESIGN_MODEL, _jar()),
            ("body-label-0", SceneObjectKind.LABEL, _label(-1, _RED)),
        ],
        render_mode=mode,
    )
    assert _RED in {_rgb(service, x, y) for x in range(90, 111, 2) for y in range(90, 111, 2)}


def _capped_cylinder(radius: float, height: float = 100.0, segments: int = 96) -> MeshGeometry:
    theta = np.linspace(0, 2 * math.pi, segments, endpoint=False)
    vertices = [
        (radius * math.cos(a), y, radius * math.sin(a)) for y in (0.0, height) for a in theta
    ] + [(0.0, 0.0, 0.0), (0.0, height, 0.0)]
    triangles = []
    for i in range(segments):
        j = (i + 1) % segments
        triangles += [(i, j, segments + j), (i, segments + j, segments + i)]
        triangles += [(2 * segments, j, i), (2 * segments + 1, segments + i, segments + j)]
    return MeshGeometry(tuple(vertices), tuple(triangles))


def test_measure_scan_stays_visible_inside_a_larger_translucent_design() -> None:
    """Measure & Design: scan r 40 mm against a see-through (SOLID) design r 42 mm."""
    rng = np.random.default_rng(3)
    theta, height = rng.uniform(0, 2 * math.pi, 20_000), rng.uniform(0, 100, 20_000)
    points = np.column_stack([40 * np.cos(theta), height, 40 * np.sin(theta)])
    scan = PointCloudGeometry(tuple(map(tuple, points.tolist())))

    def scan_pixels(mode, with_design: bool) -> int:
        service = ViewportService(QtRasterViewportAdapter())
        service.add_geometry("scan", SceneObjectKind.SCAN_MESH, scan)
        if with_design:
            service.add_geometry("design", SceneObjectKind.DESIGN_MODEL, _capped_cylinder(42.0))
            service.select("design")  # yellow, so scan cyan stays countable
        camera = ViewportCamera(yaw_degrees=0.0, pitch_degrees=20.0).fit(
            _capped_cylinder(42.0).bounds
        )  # one camera for every render, so pixel counts compare
        service.state = service._state(
            camera=camera, grid_visible=False, axes_visible=False, render_mode=mode
        )
        return _count(service, (0x4C, 0xC9, 0xF0))

    alone = scan_pixels(ViewportRenderMode.SOLID, False)
    assert scan_pixels(ViewportRenderMode.SOLID, True) >= 0.95 * alone  # see-through
    assert scan_pixels(ViewportRenderMode.SHADED, True) < 0.05 * alone  # opaque hides it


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


_MAGENTA = (255, 0, 255)


def _png() -> bytes:
    image = QImage(120, 40, QImage.Format.Format_ARGB32)
    image.fill(QColor("#d22"))
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")  # type: ignore[call-overload]
    return bytes(buffer.data().data())


def _capped_jar():
    """The real Labels > Assembled body: a revolved Design Model jar (top and bottom
    closed by centre-to-rim fans) with an all-round wrap label from label_preview_points,
    both mapped z-up -> y-up as the Assembled view does. Synthetic nominal mm_unverified."""
    create_application(["packlab-viewport-depth-jar"])
    workbench = DesignWorkbench()
    workbench.open_document(
        nominal_jar_design_document(
            height_mm=85.0, diameter_mm=50.0, created_at_utc="2026-11-29T00:00:00Z"
        ),
        part_name="body",
    )
    entry = workbench.add_label_zone(
        workbench.suggest_label_zone(LabelZoneKind.WRAP),
        boundary=LabelZoneBoundary(0.0, 0.1, 1.0, 0.9),
        variant_id="wrap",
    )
    workbench.import_artwork(entry, _png(), fit_mode="STRETCH")
    session = workbench.require_session()
    points, _colors = label_preview_points(session, entry)
    mesh = session.label_preview.mesh
    body = MeshGeometry(labels_display(np.asarray(mesh.vertices)), mesh.triangles)
    radial = np.column_stack([points[:, 0], points[:, 1], np.zeros(len(points))])
    normals = radial / np.linalg.norm(radial, axis=1, keepdims=True)  # wall: outward radial
    return body, np.asarray(labels_display(points)), np.asarray(labels_display(normals))


@pytest.fixture(scope="module")
def capped_jar():
    return _capped_jar()


def _eye(camera: ViewportCamera) -> np.ndarray:
    """Camera position in model space (where _view puts right = up = depth = 0)."""
    yaw, pitch = math.radians(camera.yaw_degrees), math.radians(camera.pitch_degrees)
    flat = math.cos(pitch) * camera.distance
    offset = (-math.sin(yaw) * flat, math.sin(pitch) * camera.distance, math.cos(yaw) * flat)
    return np.asarray(camera.target) + offset


def _count(service: ViewportService, color) -> int:
    image = service.render(QSize(360, 360))
    raw = np.frombuffer(image.constBits(), np.uint8).reshape(360, image.bytesPerLine())
    rgb = raw[:, : 360 * 4].reshape(360, 360, 4)[:, :, 2::-1]
    return int(np.all(rgb == color, axis=2).sum())


# Default camera (yaw 0 / pitch 20), high pitch through the top fan, underside through the
# bottom fan, and off-axis views; the wrap goes all round, so every view has a back half.
@pytest.mark.parametrize(
    ("yaw", "pitch"), [(0, 20), (0, 45), (0, 60), (0, -30), (300, -30), (150, 20), (90, -60)]
)
def test_back_of_a_capped_jar_label_is_hidden_and_the_front_kept(capped_jar, yaw, pitch) -> None:
    body, points, normals = capped_jar
    camera = ViewportCamera(body.bounds.center, 2.4 * 60.0, yaw, pitch)
    facing = np.einsum("ij,ij->i", normals, _eye(camera) - points)
    facing /= np.linalg.norm(_eye(camera) - points, axis=1)
    # A convex jar: a wall point is seen iff its normal faces the eye. Grazing ones skipped.
    front, back = points[facing > 0.15], points[facing < -0.15]
    assert len(front) > 500 and len(back) > 500
    colors = (_GREEN,) * len(front) + (_MAGENTA,) * len(back)
    label = PointCloudGeometry(tuple(map(tuple, np.vstack([front, back]).tolist())), colors)
    alone = PointCloudGeometry(tuple(map(tuple, front.tolist())), (_GREEN,) * len(front))
    for mode in (ViewportRenderMode.SHADED,):  # opaque, as Labels > Assembled renders
        scene = [
            ("body", SceneObjectKind.DESIGN_MODEL, body),
            ("body-label-0", SceneObjectKind.LABEL, label),
        ]
        rendered = _service(scene, camera=camera, render_mode=mode)
        reference = _service(
            [("body-label-0", SceneObjectKind.LABEL, alone)], camera=camera, render_mode=mode
        )
        assert _count(rendered, _MAGENTA) == 0, (mode, "back label shows through the jar")
        kept = _count(rendered, _GREEN) / _count(reference, _GREEN)
        assert kept > 0.97, (mode, f"front label only {kept:.3f} visible")


def test_empty_sizes_render_without_reading_a_null_depth_buffer() -> None:
    scene = [
        ("body", SceneObjectKind.DESIGN_MODEL, _jar()),
        ("body-label-0", SceneObjectKind.LABEL, _label(1, _GREEN)),
    ]
    service = _service(scene)
    for size in (QSize(0, 0), QSize(0, 120), QSize(120, 0)):
        assert service.render(size).isNull()


def test_array_cache_is_bounded_by_points_but_keeps_the_drawn_scene() -> None:
    adapter = QtRasterViewportAdapter()
    clouds = [PointCloudGeometry(_square(float(z), half=200.0, step=1.0)) for z in range(12)]
    for cloud in clouds:  # 160k points each: twelve would be ~1.9M points
        service = ViewportService(adapter)
        service.add_geometry("scan", SceneObjectKind.SCAN_MESH, cloud)
        service.state = service._state(camera=_CAMERA)
        service.render(QSize(40, 40))
    cached = sum(len(entry[1]) + len(entry[3]) for entry in adapter._arrays.values())
    assert cached <= viewport._CACHE_BUDGET
    assert adapter._arrays[id(clouds[-1])][0] is clouds[-1]  # the latest stays cached
    # A scene bigger than the budget keeps every drawn geometry (no per-frame reconvert).
    service = ViewportService(adapter)
    for index, cloud in enumerate(clouds[:8]):
        service.add_geometry(f"scan-{index}", SceneObjectKind.SCAN_MESH, cloud)
    service.state = service._state(camera=_CAMERA)
    service.render(QSize(40, 40))
    assert all(id(cloud) in adapter._arrays for cloud in clouds[:8])
