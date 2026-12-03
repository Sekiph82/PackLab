"""Measure & Design window flow on a synthetic jar + A4 mat scene (no physical claim).

Ground truth here is the synthetic generator itself: 1 reconstruction unit = 100 mm, a 70 mm
jar body, 74 mm lid, 40 mm tall, standing on a nominal PackLab A4 mat seen by 8 pinhole
cameras. Passing proves the wiring and arithmetic, not physical accuracy.
"""

from __future__ import annotations

import math
import struct
from pathlib import Path

import numpy as np
import pytest

cv2 = pytest.importorskip("cv2")
o3d = pytest.importorskip("open3d")

from PySide6.QtCore import QSettings  # noqa: E402

from packlab_studio import measure_design as md  # noqa: E402
from packlab_studio.app import create_application  # noqa: E402
from packlab_studio.measure_view import BAR_SETTING, MeasureDesignView  # noqa: E402
from packlab_studio.navigation import Route, ScanMasterEditorView  # noqa: E402

UNIT_MM = 100.0
BODY_R, LID_R, LID_FROM, HEIGHT = 0.35, 0.37, 0.33, 0.40
# Marker top-left corners on the A4 mat (mm, SVG coordinates) — see assets/calibration.
MARKERS = {0: (10, 20), 1: (160, 20), 2: (10, 227), 3: (160, 227)}
FX, WIDTH, HEIGHT_PX = 900.0, 1000, 750


def _mat_world(x_mm: float, y_mm: float) -> np.ndarray:
    """Mat centred on the origin in the z = 0 plane, in reconstruction units."""

    return np.array([(x_mm - 105.0) / UNIT_MM, (148.5 - y_mm) / UNIT_MM, 0.0])


def _mat_image(px_per_mm: int = 4) -> np.ndarray:
    image = np.full((297 * px_per_mm, 210 * px_per_mm), 255, np.uint8)
    dictionary = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_APRILTAG_36h11)
    side = 40 * px_per_mm
    for marker_id, (x, y) in MARKERS.items():
        tag = cv2.aruco.generateImageMarker(dictionary, marker_id, side)
        image[y * px_per_mm : y * px_per_mm + side, x * px_per_mm : x * px_per_mm + side] = tag
    return image


def _look_at(center: np.ndarray, target: np.ndarray) -> np.ndarray:
    z = target - center
    z /= np.linalg.norm(z)
    x = np.cross(z, [0.0, 0.0, 1.0])
    x /= np.linalg.norm(x)
    return np.stack([x, np.cross(z, x), z])


def _quaternion(rotation: np.ndarray) -> tuple[float, float, float, float]:
    vector = cv2.Rodrigues(rotation)[0].reshape(3)
    angle = float(np.linalg.norm(vector))
    axis = vector / angle if angle > 1e-12 else np.zeros(3)
    return (math.cos(angle / 2), *(axis * math.sin(angle / 2)))


def _scene(root: Path) -> Path:
    rng = np.random.default_rng(333)
    images_dir = root / "dense" / "images"
    sparse = root / "dense" / "sparse"
    mvs = root / "mvs"
    for path in (images_dir, sparse, mvs):
        path.mkdir(parents=True)
    mat = _mat_image()
    # mat pixel (u, v) -> world (homogeneous, z = 0 plane coordinates x, y, 1)
    mat_to_plane = np.array(
        [[1 / (4 * UNIT_MM), 0, -1.05], [0, -1 / (4 * UNIT_MM), 1.485], [0, 0, 1]]
    )
    intrinsics = np.array([[FX, 0, WIDTH / 2], [0, FX, HEIGHT_PX / 2], [0, 0, 1]])
    poses = []
    for index in range(8):
        angle = math.tau * index / 8
        center = np.array([2.6 * math.cos(angle), 2.6 * math.sin(angle), 2.4])
        rotation = _look_at(center, np.array([0.0, 0.0, 0.1]))
        translation = -rotation @ center
        plane_to_image = intrinsics @ np.column_stack([rotation[:, 0], rotation[:, 1], translation])
        warped = cv2.warpPerspective(
            mat, plane_to_image @ mat_to_plane, (WIDTH, HEIGHT_PX), borderValue=140
        )
        name = f"view_{index}.jpg"
        cv2.imwrite(str(images_dir / name), warped)
        poses.append((name, rotation, translation))
    with (sparse / "cameras.bin").open("wb") as handle:
        handle.write(struct.pack("<Q", 1))
        handle.write(struct.pack("<iiQQ", 1, 1, WIDTH, HEIGHT_PX))
        handle.write(struct.pack("<4d", FX, FX, WIDTH / 2, HEIGHT_PX / 2))
    with (sparse / "images.bin").open("wb") as handle:
        handle.write(struct.pack("<Q", len(poses)))
        for image_id, (name, rotation, translation) in enumerate(poses, 1):
            handle.write(struct.pack("<I", image_id))
            handle.write(struct.pack("<4d", *_quaternion(rotation)))
            handle.write(struct.pack("<3d", *translation))
            handle.write(struct.pack("<I", 1))
            handle.write(name.encode() + b"\0")
            handle.write(struct.pack("<Q", 0))
    # Dense cloud: table plane + jar wall + lid wall + lid top, 2 mm noise.
    table = np.column_stack([rng.uniform(-2, 2, (20000, 2)), np.zeros(20000)])
    theta = rng.uniform(0, math.tau, 6000)
    z_body = rng.uniform(0, LID_FROM, 6000)
    body = np.column_stack([BODY_R * np.cos(theta), BODY_R * np.sin(theta), z_body])
    theta = rng.uniform(0, math.tau, 1500)
    lid = np.column_stack(
        [LID_R * np.cos(theta), LID_R * np.sin(theta), rng.uniform(LID_FROM, HEIGHT, 1500)]
    )
    radius = LID_R * np.sqrt(rng.uniform(0, 1, 2000))
    theta = rng.uniform(0, math.tau, 2000)
    top = np.column_stack([radius * np.cos(theta), radius * np.sin(theta), np.full(2000, HEIGHT)])
    points = np.vstack([table, body, lid, top]) + rng.normal(0, 0.002, (29500, 3))
    cloud = o3d.geometry.PointCloud(o3d.utility.Vector3dVector(points))
    cloud.colors = o3d.utility.Vector3dVector(rng.uniform(0, 1, (len(points), 3)))
    model_path = mvs / "scene_dense.ply"
    o3d.io.write_point_cloud(str(model_path), cloud)
    # Companion mesh (what OpenMVS ReconstructMesh writes next to the cloud).
    jar = o3d.geometry.TriangleMesh.create_cylinder(BODY_R, LID_FROM, 64, 16)
    jar.translate((0, 0, LID_FROM / 2))
    cap = o3d.geometry.TriangleMesh.create_cylinder(LID_R, HEIGHT - LID_FROM, 64, 4)
    cap.translate((0, 0, (HEIGHT + LID_FROM) / 2 + 0.001))
    floor = o3d.geometry.TriangleMesh.create_box(4, 4, 0.001).translate((-2, -2, -0.001))
    o3d.io.write_triangle_mesh(str(mvs / "scene_dense_mesh.ply"), jar + cap + floor)
    return model_path


@pytest.fixture
def window(monkeypatch, tmp_path):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    create_application(["packlab-measure-design"])
    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(
        QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(tmp_path / "settings")
    )
    from packlab_studio.shell import StudioMainWindow

    studio = StudioMainWindow(
        diagnostics_root=tmp_path / "diagnostics", packaging_library_root=tmp_path / "library"
    )
    yield studio
    studio.close()


def test_measure_design_buttons_drive_the_full_flow(window, tmp_path) -> None:
    model_path = _scene(tmp_path / "scene")
    window.new_project(tmp_path / "project", "Synthetic jar")
    view = window.route_stack.views[Route.MEASURE_DESIGN]
    assert isinstance(view, MeasureDesignView)
    view._choose_file = lambda _parent: str(model_path)
    view.open_button.click()
    assert "8 COLMAP cameras" in view.results.text(), view.status.text()

    view.isolate_button.click()
    assert view.isolation is not None, view.status.text()
    kept = view.model.points[view.isolation.object_indices]
    assert len(kept) > 8000 and np.abs(kept[:, :2]).max() < 0.45  # table removed
    assert not view.viewer.canvas.pixmap().isNull()

    view.bar_mm.setValue(100.0)
    view.marker_button.click()
    assert view.scale is not None, view.status.text()
    assert view.scale.source == "mat_markers"
    assert view.scale.mm_per_unit == pytest.approx(UNIT_MM, rel=0.02)
    assert view.scale.provenance.scale_state.value == "metric-unverified"

    view.measure_button.click()
    result = view.measurements
    assert result is not None, view.status.text()
    assert result.get("height").value_mm == pytest.approx(40.0, abs=2.0)
    assert result.get("max_body_diameter").value_mm == pytest.approx(70.0, abs=2.0)
    assert result.get("lid_diameter").value_mm == pytest.approx(74.0, abs=2.5)
    assert result.get("height").report.propagated_standard_uncertainty > 0
    assert "mm_unverified" in view.results.text()

    view._choose_save = lambda _parent, name: str(tmp_path / "report.json")
    view.report_button.click()
    assert (tmp_path / "report.json").is_file() and (tmp_path / "report.md").is_file()

    view.promote_button.click()
    assert view.scan_master is not None, view.status.text()
    assert window.project_manager.selected_scan_master_revision().revision_id == (
        view.scan_master.revision_id
    )

    view.fit_button.click()  # one press: the software decides the straight-jar partition
    assert view.design is not None, view.status.text()
    assert "software-detected, not owner-confirmed" in view.status.text()
    assert "software-decided (not owner-reviewed) jar zone partition" in view.status.text()
    first_revision = view.design.model.revision_id
    view.height_mm.setValue(view.design.height + 5.0)
    view.apply_button.click()
    assert view.design.model.revision_id != first_revision
    preview = np.asarray(view.design.preview_mesh().vertices)
    assert np.ptp(preview[:, 2]) == pytest.approx(view.design.height, rel=1e-6)
    view.save_button.click()
    assert view.saved_design_path is not None and view.saved_design_path.is_file()
    assert "derived" in view.saved_design_path.parts


def test_manual_reference_scale_and_editor_promotion(window, tmp_path) -> None:
    model_path = _scene(tmp_path / "scene")
    window.new_project(tmp_path / "project", "Synthetic jar")
    view = window.route_stack.views[Route.MEASURE_DESIGN]
    assert view.load(model_path)
    view.isolate_button.click()
    # Prefilled axis base/top points; owner enters the jar's caliper height.
    view.known_mm.setValue(40.0)
    view.manual_button.click()
    assert view.scale is not None and view.scale.source == "manual_reference"
    assert view.scale.mm_per_unit == pytest.approx(UNIT_MM, rel=0.05)

    editor = window.route_stack.views[Route.EDITOR]
    assert isinstance(editor, ScanMasterEditorView)
    editor.actor_input.setText("owner")
    editor.reason_input.setText("Cleaned object selection from Measure & Design.")
    editor.promote_button.click()
    assert editor.status.text().startswith("Selected Scan Master scan-master:"), (
        editor.status.text()
    )


def test_print_correction_persists_and_scales_marker_side(window) -> None:
    view = window.route_stack.views[Route.MEASURE_DESIGN]
    view.bar_mm.setValue(98.0)
    assert float(QSettings().value(BAR_SETTING)) == 98.0
    reference = md.mat_reference(0.98, "synthetic_test_fixture")[0]
    assert reference.side_length == pytest.approx(39.2)


def test_save_printable_mat_writes_the_versioned_svg(window, tmp_path) -> None:
    view = window.route_stack.views[Route.MEASURE_DESIGN]
    target = tmp_path / "mat.svg"
    view._choose_mat_save = lambda _parent, _name: str(tmp_path / "mat")  # no suffix typed
    view.save_mat_button.click()
    source = (
        Path(__file__).resolve().parents[2] / "assets/calibration/a4-packlab-calibration-mat.svg"
    )
    assert target.read_bytes() == source.read_bytes()
    assert "print at 100 %" in view.status.text()


def test_marker_scale_without_markers_points_to_manual(tmp_path) -> None:
    model_path = _scene(tmp_path / "scene")
    model = md.load_model(model_path)
    images, sparse = md.find_colmap_workspace(model_path)
    for image in images.iterdir():
        cv2.imwrite(str(image), np.full((HEIGHT_PX, WIDTH), 200, np.uint8))
    cameras = md.read_colmap_cameras(sparse)
    isolation = md.isolate_object(model, cameras)
    with pytest.raises(md.MeasureDesignError, match="manual reference"):
        md.estimate_marker_scale(model, isolation, cameras, images, "camera-test")


def test_build_next_step_and_latest_project_build_feed_measure_design(window, tmp_path) -> None:
    from PySide6.QtWidgets import QPushButton

    from packlab_studio.build_model import BuildModelView, BuildResult

    metadata = window.new_project(tmp_path / "project", "Synthetic jar")
    view = window.route_stack.views[Route.MEASURE_DESIGN]
    view.latest_button.click()
    assert view.model is None and "Build model first" in view.status.text()
    # A build workspace in the project (layout written by BuildModelController).
    workspace = tmp_path / "project" / "working" / "reconstruction" / "r1" / "outputs"
    model_path = _scene(workspace.parent / "scene-root")
    (workspace / "mvs").mkdir(parents=True)
    import shutil

    shutil.copytree(model_path.parent.parent / "dense", workspace / "dense")
    for item in model_path.parent.iterdir():
        shutil.copy(item, workspace / "mvs" / item.name)
    built = workspace / "mvs" / "scene_dense.ply"
    assert md.latest_built_model(tmp_path / "project") == built
    builds = window.route_stack.views[Route.RECONSTRUCTION]
    assert isinstance(builds, BuildModelView)
    builds.track("job-1", "capture-1")
    builds.show_result(BuildResult("job-1", "capture-1", "succeeded", "Built.", model_path=built))
    step = next(
        b for b in builds.findChildren(QPushButton) if b.text() == "Object-only, scale and measure"
    )
    step.click()
    assert window.navigation.current_route is Route.MEASURE_DESIGN
    assert view.model is not None and view.model.path == built
    assert "8 COLMAP cameras" in view.results.text()
    assert metadata.project_id == window.project_manager.current.project_id


def test_unverified_mat_print_can_never_promote_to_metric_verified(tmp_path) -> None:
    from packlab_core.calibration.scale_provenance import (
        ScalePromotionEvidence,
        ScaleProvenanceError,
        VerifiedPhysicalReference,
        promote_scale_provenance,
    )

    model_path = _scene(tmp_path / "scene")
    model = md.load_model(model_path)
    images, sparse = md.find_colmap_workspace(model_path)
    cameras = md.read_colmap_cameras(sparse)
    isolation = md.isolate_object(model, cameras)
    scale = md.estimate_marker_scale(model, isolation, cameras, images, "camera-test")
    references = scale.provenance.physical_references
    assert references and {r["evidence_class"] for r in references} == {"owner_unverified_print"}
    # Even a complete, accepted owner record cannot lift unverified-print references.
    evidence = ScalePromotionEvidence(
        "accepted_owner_physical",
        "owner_controlled_physical_record",
        "caliper-record-1",
        "a" * 64,
        "ACCEPTED_FOR_CAPTURE",
        "2026-11-21T00:00:00Z",
        "owner",
        "caliper",
        True,
        tuple(
            VerifiedPhysicalReference(
                r["reference_id"] + f"-{r['marker_id']}",
                r["reference_digest"],
                r["marker_id"],
                r["value"],
            )
            for r in references[:1]
        ),
    )
    with pytest.raises(ScaleProvenanceError):
        promote_scale_provenance(scale.provenance, evidence)
    manual = md.manual_scale(model, (0.0, 0.0, 0.0), (0.0, 0.0, 0.4), 40.0)
    with pytest.raises(ScaleProvenanceError):
        promote_scale_provenance(manual.provenance, evidence)


def _ring_scan_master(
    *,
    radius_x: float,
    radius_y: float,
    arc: float,
    centre: tuple[float, float] = (0.0, 0.0),
    noise: float = 0.0,
    outliers: int = 0,
    inward: int = 0,
    dent: float = 0.0,
    count: int = 64,
    level_mm: float = 1.25,
    seed: int = 1,
):
    """Synthetic straight jar wall (40 mm tall); optional off-axis centre, radial noise
    (mm, 1 sigma), stray vertices pushed 4-6 mm outward (lid lip / background bleed) and
    vertices pulled 6-10 mm inward (a mesh sheet inside the jar, a lid step face); ``dent``
    pulls a 60-degree sector of the whole wall inward (a genuinely non-round package)."""

    from packlab_core.geometry_adapter import TriangleMeshData
    from packlab_core.reconstruction import ScaleState
    from packlab_core.scan_master import ScanMasterRevision, mesh_sha256

    levels = list(np.arange(0.0, 40.0 + 1e-9, level_mm))  # 40 mm tall straight jar
    rng = np.random.default_rng(seed)
    size = len(levels) * (count + 1)
    bump = rng.normal(0.0, noise, size) if noise else np.zeros(size)
    if outliers:
        bump[rng.choice(len(bump), outliers, replace=False)] += rng.uniform(4.0, 6.0, outliers)
    if inward:
        bump[rng.choice(len(bump), inward, replace=False)] -= rng.uniform(6.0, 10.0, inward)

    def sector(i: int) -> float:
        return dent if 0.5 <= arc * i / count < 0.5 + math.pi / 3 else 0.0

    vertices = [
        (
            centre[0] + (radius_x + bump[k] - sector(i)) * math.cos(arc * i / count),
            centre[1] + (radius_y + bump[k] - sector(i)) * math.sin(arc * i / count),
            z,
        )
        for k, (z, i) in enumerate(
            (z, i) for z in levels for i in range(count + (0 if arc >= math.tau else 1))
        )
    ]
    ring = count + (0 if arc >= math.tau else 1)
    faces = []
    for level in range(len(levels) - 1):
        for i in range(ring if arc >= math.tau else ring - 1):
            j = (i + 1) % ring
            a, b, c, d = (
                level * ring + i,
                level * ring + j,
                (level + 1) * ring + j,
                (level + 1) * ring + i,
            )
            faces.extend(((a, b, c), (a, c, d)))
    mesh = TriangleMeshData(tuple(vertices), tuple(faces))
    project = "0d6b5b12-18f4-4e8a-9d0d-62fe7116212a"  # UUID starting with a digit
    return ScanMasterRevision(
        "scan-master-ring",
        project,
        mesh,
        {
            "scan_master_revision_id": "scan-master-ring",
            "project_id": project,
            "authority_class": "SCAN_MASTER",
            "output_geometry_sha256": mesh_sha256(mesh),
            "reconstruction_revision_id": "reconstruction-r1",
            "scale_state": ScaleState.METRIC_UNVERIFIED.value,
            "scale_provenance_id": "scale-r1",
            "physical_accuracy_validation_status": "DEFERRED_OWNER_VALIDATION",
            "mold_use_authorized": False,
        },
    )


def test_owner_review_policy_has_fixed_bounds_and_refuses_outside_them() -> None:
    round_jar = _ring_scan_master(radius_x=35.0, radius_y=35.0, arc=math.tau)
    design = md.fit_design_model(round_jar, actor_id="owner", owner_review=True)
    assert design.model.project_id.startswith("0")  # digit-leading UUID end to end
    # Not round about the axis (ellipse): refused before any policy relaxation.
    oval = _ring_scan_master(radius_x=40.0, radius_y=30.0, arc=math.tau)
    with pytest.raises(md.MeasureDesignError, match="not round about the measured axis"):
        md.fit_design_model(oval, actor_id="owner", owner_review=True)
    # Round about the axis but only a quarter of the ring observed: outside both bounds
    # (a half ring, core coverage 0.68 / section CV 0.36, is still accepted).
    half = _ring_scan_master(radius_x=35.0, radius_y=35.0, arc=math.tau * 0.25)
    with pytest.raises(md.MeasureDesignError, match="owner-review bounds"):
        md.fit_design_model(half, actor_id="owner", owner_review=True)
    assert md.OWNER_REVIEW_MIN_ANGULAR_COVERAGE == 0.60
    assert md.OWNER_REVIEW_MAX_SECTION_CV == 0.45


def _origin_axis_cv(mesh) -> float:
    """origin/main ``axis_radial_cv``: worst slice CV about the Scan Master z axis."""

    vertices = np.asarray(mesh.vertices)
    radial = np.linalg.norm(vertices[:, :2], axis=1)
    top = float(vertices[:, 2].max())
    worst = 0.0
    for low in np.linspace(0.15, 0.75, 5) * top:
        ring = radial[(vertices[:, 2] >= low) & (vertices[:, 2] < low + 0.1 * top)]
        if len(ring) >= 8:
            worst = max(worst, float(np.std(ring) / np.mean(ring)))
    return worst


def test_roundness_gate_is_robust_on_noisy_partial_off_axis_jars() -> None:
    """PL-0462: a real-looking wall (2/3 seen, 0.3 mm noise, ~1 % stray points, axis 2.5 mm
    off the measured centre) fits repeatably; the 0.05 gate itself is unchanged."""

    assert md.OWNER_REVIEW_MAX_AXIS_CV == 0.05
    jar = _ring_scan_master(
        radius_x=36.0,
        radius_y=36.0,
        arc=math.tau * 2 / 3,
        centre=(2.5, -0.5),
        noise=0.3,
        outliers=10,
        inward=10,
    )
    # The old origin-centred CV fails this jar; the bounded axis recovers the true centre.
    assert _origin_axis_cv(jar.mesh) > 0.05
    roundness = md.robust_axis_roundness(jar.mesh)
    assert roundness == md.robust_axis_roundness(jar.mesh)  # seeded: same input, same answer
    assert roundness.axis_source == "fitted_circle"
    assert math.dist(roundness.axis_xy_mm, (2.5, -0.5)) < 0.3
    assert abs(roundness.radius_mm - 36.0) < 0.3
    assert roundness.radial_cv < 0.03 and roundness.slices_used == 5
    assert 0.95 < roundness.axis_inlier_fraction < 1.0  # the stray points are not inliers
    first = md.fit_design_model(jar, actor_id="owner", owner_review=True)
    second = md.fit_design_model(jar, actor_id="owner", owner_review=True)
    assert (first.height, first.diameter) == (second.height, second.diameter)
    assert roundness.method in first.notes[-1] and "axis inliers" in first.notes[-1]
    # A sliver of wall (1/8 of the ring) cannot be judged at all.
    sliver = _ring_scan_master(radius_x=36.0, radius_y=36.0, arc=math.tau / 8, noise=0.3)
    with pytest.raises(md.MeasureDesignError, match="cannot judge roundness") as error:
        md.fit_design_model(sliver, actor_id="owner", owner_review=True)
    assert "take more photos from the side" in str(error.value)


@pytest.mark.parametrize(
    "shape",
    [
        {"radius_x": 40.0, "radius_y": 31.0, "arc": math.tau * fraction}
        for fraction in (0.4, 0.5, 0.6, 2 / 3)
    ]
    + [
        {"radius_x": 36.0, "radius_y": 36.0, "arc": math.tau * 2 / 3, "dent": dent}
        for dent in (4.0, 6.0)
    ]
    + [{"radius_x": 36.0, "radius_y": 36.0, "arc": math.tau, "dent": 6.0}],
    ids=["oval-40", "oval-50", "oval-60", "oval-67", "dent4-67", "dent6-67", "dent6-full"],
)
def test_roundness_gate_never_accepts_what_the_axis_centred_gate_refused(shape) -> None:
    """Review V01 HIGH-1: a free circle fits a 40-60 % arc of an oval 12-15 mm off axis with a
    low CV. The axis may move only ~10 % of the radius, so these stay refused."""

    scan = _ring_scan_master(noise=0.3, **shape)
    assert _origin_axis_cv(scan.mesh) > md.OWNER_REVIEW_MAX_AXIS_CV
    roundness = md.robust_axis_roundness(scan.mesh)
    assert roundness.radial_cv > md.OWNER_REVIEW_MAX_AXIS_CV
    if "dent" not in shape:
        assert roundness.axis_source == "measured_axis"
    with pytest.raises(md.MeasureDesignError, match="not round about the measured axis") as error:
        md.fit_design_model(scan, actor_id="owner", owner_review=True)
    assert "take more photos from the side at middle height" in str(error.value)


@pytest.mark.parametrize(
    ("count", "level_mm", "fits"), [(64, 1.25, True), (40, 2.0, True), (20, 3.8, False)]
)
def test_small_jar_coverage_rule_at_mesh_density(count: int, level_mm: float, fits: bool) -> None:
    """Review V01 MEDIUM-2: the >= 2 vertices per 10-degree bin rule on a fully seen 24 mm vial.
    Vertex spacing 1.2 mm and 1.9-2.0 mm (test-333 walls: ~1.8 mm) is judged and fits; a 3.8 mm
    mesh leaves one vertex per bin per slice and cannot be judged. The rule depends on mesh
    density x object size; objects under ~25 mm need meshes finer than ~2 mm."""

    vial = _ring_scan_master(
        radius_x=12.0, radius_y=12.0, arc=math.tau, count=count, level_mm=level_mm, noise=0.1
    )
    roundness = md.robust_axis_roundness(vial.mesh)
    if fits:
        assert roundness.slices_used == 5 and roundness.radial_cv < 0.02
        md.fit_design_model(vial, actor_id="owner", owner_review=True)
    else:
        assert roundness.slices_used < md.ROUNDNESS_MIN_SLICES
        with pytest.raises(md.MeasureDesignError):  # core profile already refuses it too
            md.fit_design_model(vial, actor_id="owner", owner_review=True)


def test_single_vertex_bins_are_not_roundness_evidence() -> None:
    """PL-0462: a wall seen as one vertex per 10-degree bin (the test-333 rebuilds) cannot be
    judged, so rebuilds of one capture give the same refusal instead of a random verdict."""

    from packlab_core.geometry_adapter import TriangleMeshData

    rng = np.random.default_rng(5)
    vertices = [(0.0, 0.0, 40.0)] + [
        (36 * math.cos(a), 36 * math.sin(a), z)
        for z in np.arange(0.5, 40, 4.0)  # one ring per 4 mm slice
        for a in np.radians(np.arange(5, 240, 10)) + rng.normal(0, 0.01, 24)
    ]
    sparse = md.robust_axis_roundness(TriangleMeshData(tuple(vertices), ((0, 1, 2),)))
    assert sparse.slices_used == 0 and sparse.method == md.ROUNDNESS_METHOD
    assert "min2" in md.ROUNDNESS_METHOD


def test_support_plane_fit_is_seeded_and_repeatable() -> None:
    """PL-0462: open3d's threaded segment_plane gave a different plane per run of one file."""

    rng = np.random.default_rng(3)
    table = np.c_[rng.uniform(-1, 1, (4000, 2)), rng.normal(0.0, 0.001, 4000)]
    clutter = rng.uniform(-1, 1, (1500, 3)) * [0.3, 0.3, 0.5] + [0, 0, 0.3]
    rotation = np.array([[1.0, 0.0, 0.0], [0.0, 0.8, -0.6], [0.0, 0.6, 0.8]])  # local z -> up
    points = np.vstack([table, clutter]) @ rotation
    normal, offset, inliers = md._fit_plane(points, 0.004)
    again = md._fit_plane(points, 0.004)
    assert np.array_equal(normal, again[0]) and offset == again[1]
    assert np.array_equal(inliers, again[2])
    assert abs(abs(normal @ np.array([0.0, 0.6, 0.8])) - 1.0) < 1e-4
    assert len(inliers) >= 3900


# ---------------------------------------------------------------- PL-0447 / PL-0456


def _promoted_design(window, tmp_path, root_name: str = "project"):
    """Synthetic jar -> Scan Master promoted in the project -> fitted Design Model."""

    model_path = _scene(tmp_path / "scene")
    window.new_project(tmp_path / root_name, "Synthetic jar")
    view = window.route_stack.views[Route.MEASURE_DESIGN]
    assert view.load(model_path)
    view.isolate_button.click()
    view.bar_mm.setValue(100.0)
    view.marker_button.click()
    view.promote_button.click()
    assert view.scan_master is not None, view.status.text()
    view.fit_button.click()
    assert view.design is not None, view.status.text()
    return view


def _save_with_height(view, height: float) -> str:
    view.height_mm.setValue(height)
    view.apply_button.click()
    view.save_button.click()
    assert "current Design Model" in view.status.text(), view.status.text()
    return view.design.model.revision_id


def test_design_model_revisions_are_project_authority_with_undo_redo(window, tmp_path) -> None:
    import json

    from packlab_studio.project import ProjectManager

    view = _promoted_design(window, tmp_path)
    manager = window.project_manager
    scan_master_id = view.scan_master.revision_id
    first = _save_with_height(view, 45.0)
    # File stays at derived/design_model/<id>.json, contract v1 (labels branch reads it).
    assert view.saved_design_path.parent == tmp_path / "project" / "derived" / "design_model"
    document = json.loads(view.saved_design_path.read_text(encoding="utf-8"))
    assert document["contract"] == "packlab.studio-design-model-revision.v1"
    record, loaded = manager.selected_design_model()
    assert record["revision_id"] == first == loaded["design_model_revision_id"]
    assert record["scan_master_revision_id"] == scan_master_id
    assert record["mold_use_authorized"] is False
    assert "Project Design Model (current)" in view.project_design.text()
    assert not window.isWindowModified()

    second = _save_with_height(view, 50.0)
    assert manager.selected_design_model()[0]["revision_id"] == second
    with pytest.raises(Exception, match="append-only|already exists"):
        manager.persist_design_model_revision(
            view.design.as_dict(), expected_revision=manager.current.revision
        )

    assert window.undo_action.isEnabled()
    window.undo_action.trigger()
    assert manager.selected_design_model()[0]["revision_id"] == first
    assert "H 45.00" in view.project_design.text()
    window.redo_action.trigger()
    assert manager.selected_design_model()[0]["revision_id"] == second
    # Undo, then a new save: the undone revision is skipped by later undos.
    window.undo()
    third = _save_with_height(view, 55.0)
    assert not window.redo_action.isEnabled()
    window.undo()
    assert manager.selected_design_model()[0]["revision_id"] == first
    window.undo()
    fitted = manager.selected_design_model()[0]["revision_id"]  # the revision Fit saved
    assert fitted not in (first, second, third)
    window.undo()
    assert manager.selected_design_model() is None  # before the Fit
    _, state = manager._read_authority(manager.layout)
    # Records stay append-only; undo/redo only moved the pointer and logged events.
    assert [item["revision_id"] for item in state["design_model_revisions"]] == [
        fitted,
        first,
        second,
        third,
    ]
    assert [event["reason"] for event in state["design_model_selection_events"]] == [
        "saved",
        "saved",
        "saved",
        "undo",
        "redo",
        "undo",
        "saved",
        "undo",
        "undo",
        "undo",
    ]
    window.redo()  # back to the fit, first, then third (the superseded second is skipped)
    window.redo()
    window.redo()
    assert manager.selected_design_model()[0]["revision_id"] == third

    window.close_project()
    reopened = ProjectManager()
    reopened.open_project(tmp_path / "project")
    assert reopened.selected_design_model()[0]["revision_id"] == third
    assert reopened.can_undo()
    window.open_project(tmp_path / "project")
    assert "H 55.00" in view.project_design.text()
    assert view.scan_master.revision_id == scan_master_id  # Fit available after reopen
    assert view.fit_button.isEnabled()


def test_design_model_registration_refuses_foreign_lineage(window, tmp_path) -> None:
    from packlab_studio.project import ProjectError

    view = _promoted_design(window, tmp_path)
    manager = window.project_manager
    document = view.design.as_dict()
    document["model"] = dict(document["model"])
    document["model"]["parent"] = {
        **document["model"]["parent"],
        "scan_master_revision_id": "scan-master:" + "0" * 64,
    }
    with pytest.raises(ProjectError, match="Scan Master persisted in this project"):
        manager.persist_design_model_revision(document, expected_revision=manager.current.revision)
    document = view.design.as_dict()
    document["mold_use_authorized"] = True
    with pytest.raises(ProjectError, match="invalid"):
        manager.persist_design_model_revision(document, expected_revision=manager.current.revision)
    # Only the revision the Fit itself saved exists; neither refused document was written.
    saved = list((tmp_path / "project" / "derived" / "design_model").glob("*.json"))
    assert len(saved) == 1 and view.design.model.revision_id.split(":")[-1][:8] in saved[0].name


def test_autosave_crash_recovery_dialog_and_portability(window, tmp_path) -> None:
    import time

    from packlab_studio.shell import AUTOSAVE_DRAFT_JOB, StudioMainWindow

    app = create_application(["packlab-history"])
    view = _promoted_design(window, tmp_path)
    window.autosave_timer.setInterval(10)
    view.height_mm.setValue(47.5)
    assert window.isWindowModified() and window.autosave_timer.isActive()
    for _ in range(100):
        app.processEvents()
        if not window.autosave_timer.isActive():
            break
        time.sleep(0.02)
    draft = tmp_path / "project" / "temp" / "autosave" / "design-model-draft.json"
    assert draft.is_file() and "autosaved" in window.save_indicator.text()

    # "Crash": the first window never closes cleanly; a second instance opens the project.
    def restart(name: str) -> StudioMainWindow:
        studio = StudioMainWindow(
            diagnostics_root=tmp_path / f"diagnostics-{name}",
            packaging_library_root=tmp_path / f"library-{name}",
        )
        studio.open_project(tmp_path / "project")
        app.processEvents()
        return studio

    second = restart("second")
    try:
        assert [item.job_id for item in second.recovery_items] == [AUTOSAVE_DRAFT_JOB]
        dialog = second.recovery_dialog
        assert dialog is not None and dialog.isVisible()
        dialog.buttons[AUTOSAVE_DRAFT_JOB][0].click()  # Recover
        restored = second.route_stack.views[Route.MEASURE_DESIGN]
        assert restored.design is not None, restored.status.text()
        assert restored.design.height == pytest.approx(47.5)
        assert draft.is_file() and not dialog.isVisible()
        assert second.isWindowModified()

        box = second.show_portability_report()
        assert box is not None and "portable" in box.text()
        assert "integrity layout: pass" in box.informativeText()
        # Second "crash" after another autosave; discard it on the next start.
        assert second.autosave_draft()
    finally:
        second.hide()
    third = restart("third")
    try:
        dialog = third.recovery_dialog
        assert dialog is not None
        dialog.buttons[AUTOSAVE_DRAFT_JOB][1].click()  # Discard
        assert not draft.exists()
        assert third.recovery_items == ()
    finally:
        third.close()


def test_failed_commit_leaves_no_file_refusals_and_tamper(window, tmp_path) -> None:
    from packlab_studio.project import ProjectError

    view = _promoted_design(window, tmp_path)
    manager = window.project_manager
    design_dir = tmp_path / "project" / "derived" / "design_model"
    # M1: the authority commit fails (disk full) -> no orphan file; the retry succeeds.
    fitted = set(design_dir.glob("*.json"))  # the Fit saved its own revision
    assert len(fitted) == 1
    view.save_button.click()  # same revision again: not an error, nothing written
    assert "already saved" in view.status.text(), view.status.text()
    view.height_mm.setValue(view.design.height + 3.0)
    view.apply_button.click()
    reader = manager._free_space_reader
    manager._free_space_reader = lambda _path: 0
    view.save_button.click()
    assert "insufficient disk space" in view.status.text()
    assert set(design_dir.glob("*.json")) == fitted
    manager._free_space_reader = reader
    first = _save_with_height(view, view.design.height)
    second = _save_with_height(view, 50.0)

    # Selection changed outside history: Undo is disabled and refuses, nothing clobbered.
    _, state = manager._read_authority(manager.layout)
    manager.commit_edit(
        {**state, "active_design_model_revision_id": first},
        expected_revision=manager.current.revision,
    )
    assert not manager.can_undo() and not window.undo_action.isEnabled()
    assert window.undo() is None
    assert manager.selected_design_model()[0]["revision_id"] == first
    manager.commit_edit(
        {**state, "active_design_model_revision_id": second},
        expected_revision=manager.current.revision,
    )

    # Undoing past the Scan Master promotion clears the view's Scan Master (Fit disabled).
    assert window.undo() is not None and window.undo() is not None  # second, first
    assert window.undo() is not None  # the revision Fit saved
    assert window.undo() is not None  # Scan Master selection
    assert manager.selected_scan_master_revision_id() is None
    assert view.scan_master is None  # Fit stays enabled: it says what is missing
    window.redo()
    assert view.scan_master is not None and view.fit_button.isEnabled()

    # Digest tamper on the selected artifact is refused and shown, not trusted.
    window.redo()
    artifact = tmp_path / "project" / manager.selected_design_model()[0]["artifact_path"]
    artifact.write_bytes(artifact.read_bytes() + b" ")
    with pytest.raises(ProjectError, match="digest mismatch"):
        manager.selected_design_model()
    view.refresh_project_design()
    assert "unreadable" in view.project_design.text()


def test_invalid_autosave_checkpoint_can_only_be_discarded(window, tmp_path) -> None:
    from packlab_studio.shell import AUTOSAVE_DRAFT_JOB, StudioMainWindow

    app = create_application(["packlab-history"])
    _promoted_design(window, tmp_path)
    assert window.autosave_draft()
    draft = tmp_path / "project" / "temp" / "autosave" / "design-model-draft.json"
    draft.write_text('{"contract": "tampered"}', encoding="utf-8")
    window.hide()  # "crash": no clean close
    studio = StudioMainWindow(
        diagnostics_root=tmp_path / "diagnostics-invalid",
        packaging_library_root=tmp_path / "library-invalid",
    )
    try:
        studio.open_project(tmp_path / "project")
        app.processEvents()
        assert studio.recovery_items[0].status.value == "invalid"
        accept, discard = studio.recovery_dialog.buttons[AUTOSAVE_DRAFT_JOB]
        assert not accept.isEnabled() and accept.text() == "Invalid"
        assert studio.accept_recovery(AUTOSAVE_DRAFT_JOB) is not None
        assert studio.route_stack.views[Route.MEASURE_DESIGN].design is None  # not restored
    finally:
        studio.close()


def test_fit_never_fits_an_older_scan_master_for_a_freshly_loaded_model(window, tmp_path) -> None:
    """Review H1: with a model loaded but not measured, Fit must not fall back to the
    project's previous Scan Master (and save it under the loaded part)."""
    view = _promoted_design(window, tmp_path)
    manager = window.project_manager
    before = manager.selected_design_model()[0]["revision_id"]
    assert view.load(view.model.path)  # a fresh load: no frame yet
    view.loaded_part = "closure"
    view.fit_button.click()
    assert view.design is None
    assert "not measured yet" in view.status.text(), view.status.text()
    assert manager.selected_design_model()[0]["revision_id"] == before
    assert manager.part_design_model("closure") is None


def test_fit_again_and_save_after_undo_stay_truthful(window, tmp_path) -> None:
    """Review M1/M2/M4/L1: no duplicate revisions, no stale "current" claim, no dead end."""
    view = _promoted_design(window, tmp_path)
    manager = window.project_manager
    fitted = view.design.model.revision_id
    _, state = manager._read_authority(manager.layout)
    count = len(state["design_model_revisions"])

    view.fit_button.click()  # nothing changed: no new revision
    assert "already fitted and saved" in view.status.text(), view.status.text()
    _, state = manager._read_authority(manager.layout)
    assert len(state["design_model_revisions"]) == count
    view.promote_button.click()
    assert "already the Scan Master" in view.status.text(), view.status.text()

    window.undo()  # the Design Model the Fit saved
    assert manager.selected_design_model() is None
    view.save_button.click()
    assert "no longer the project's current" in view.status.text(), view.status.text()
    window.redo()
    view.save_button.click()
    assert "already saved" in view.status.text(), view.status.text()
    assert manager.selected_design_model()[0]["revision_id"] == fitted

    window.undo()
    window.undo()  # the Scan Master selection
    assert manager.selected_scan_master_revision_id() is None
    view.fit_button.click()
    assert "no longer the selected one" in view.status.text(), view.status.text()
    window.redo()
    view.fit_button.click()  # fits again (the design was cleared by the undo) and saves
    assert view.design is not None, view.status.text()


def test_a_recovered_draft_stays_offered_until_the_restored_design_is_saved(
    window, tmp_path, monkeypatch
) -> None:
    """Accepting only keeps the file; the checkpoint stays until the draft is saved, so a
    re-fit that fails (or a window closed during it) does not lose the owner's edits."""
    import time

    from packlab_studio.recovery import RecoveryStatus
    from packlab_studio.shell import AUTOSAVE_DRAFT_JOB, StudioMainWindow

    app = create_application(["packlab-history"])
    view = _promoted_design(window, tmp_path)
    view.height_mm.setValue(47.5)
    assert window.autosave_draft()
    window.hide()  # "crash"

    def restart(name: str) -> StudioMainWindow:
        studio = StudioMainWindow(
            diagnostics_root=tmp_path / f"diagnostics-{name}",
            packaging_library_root=tmp_path / f"library-{name}",
        )
        studio.open_project(tmp_path / "project")
        app.processEvents()
        return studio

    def offered(studio: StudioMainWindow) -> list[str]:
        return [
            item.job_id
            for item in studio.project_manager.recovery.inspect()
            if item.status is RecoveryStatus.RESUMABLE
        ]

    # 1. The re-fit fails on the worker: the draft is still offered.
    second = restart("second")
    try:
        restored = second.route_stack.views[Route.MEASURE_DESIGN]
        restored.background = True

        real = md.fit_design_automatically

        def broken(*_args, **_kwargs):
            raise md.MeasureDesignError("fit failed")

        monkeypatch.setattr(md, "fit_design_automatically", broken)
        assert second.accept_recovery(AUTOSAVE_DRAFT_JOB) is not None
        deadline = time.monotonic() + 60
        while restored.busy:
            assert time.monotonic() < deadline
            app.processEvents()
            time.sleep(0.01)
        assert restored.design is None and "fit failed" in restored.status.text()
        assert offered(second) == [AUTOSAVE_DRAFT_JOB]
    finally:
        second.hide()
    monkeypatch.setattr(md, "fit_design_automatically", real)

    # 2. The page is busy when the owner accepts: the draft is restored once it is free.
    third = restart("third")
    try:
        page = third.route_stack.views[Route.MEASURE_DESIGN]
        page._step = (object(), "Open", None, None, None)  # a step in flight
        assert third.accept_recovery(AUTOSAVE_DRAFT_JOB) is not None
        assert "waiting for the step" in page.status.text() and page.design is None
        assert offered(third) == [AUTOSAVE_DRAFT_JOB]
        for _ in range(30):  # still busy: nothing restored
            app.processEvents()
            time.sleep(0.02)
        assert page.design is None
        page._step = None  # the step is done
        deadline = time.monotonic() + 30
        while page.design is None:
            assert time.monotonic() < deadline, page.status.text()
            app.processEvents()
            time.sleep(0.02)
        assert page.design.height == pytest.approx(47.5)
        # A design is on the page by the time the step ends: the old draft is not laid
        # over it.
        current = page.design
        page._step = (object(), "Open", None, None, None)
        assert third.accept_recovery(AUTOSAVE_DRAFT_JOB) is not None
        page._step = None
        for _ in range(40):
            app.processEvents()
            time.sleep(0.02)
        assert page.design is current
        assert "not restored" in page.status.text()  # the skip is said, not silent
        # An unreadable recovery record while waiting: nothing restored, the reason is said.
        page._step = (object(), "Open", None, None, None)
        assert third.accept_recovery(AUTOSAVE_DRAFT_JOB) is not None

        def unreadable():
            raise ValueError("bad record")

        third.project_manager.recovery.inspect = unreadable  # instance attribute only
        page._step = None
        for _ in range(40):
            app.processEvents()
            time.sleep(0.02)
        assert page.design is current
        assert "cannot be read: bad record" in page.status.text()
        del third.project_manager.recovery.inspect
    finally:
        third.hide()

    # 3. Restored and saved: the draft is no longer offered.
    fourth = restart("fourth")
    try:
        page = fourth.route_stack.views[Route.MEASURE_DESIGN]
        assert fourth.accept_recovery(AUTOSAVE_DRAFT_JOB) is not None
        assert page.design is not None, page.status.text()
        assert page.design.height == pytest.approx(47.5)
        assert offered(fourth) == [AUTOSAVE_DRAFT_JOB]  # restored, not saved yet
        page.save_button.click()
        assert offered(fourth) == [], page.status.text()
    finally:
        fourth.close()
