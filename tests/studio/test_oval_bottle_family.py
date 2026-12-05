"""PL-0492 oval / flat bottle Design Model through the real StudioMainWindow offscreen.

The Scan Masters are synthetic meshes (exact superellipse walls of known size); passing
proves the fit -> confirm -> edit -> save -> labels -> reopen -> STEP/STL wiring and
lineage, not physical accuracy (METRIC_UNVERIFIED, DEFERRED_OWNER_VALIDATION).
"""

from __future__ import annotations

import hashlib
import json
import math

import numpy as np
import pytest

pytest.importorskip("cv2")
pytest.importorskip("open3d")

from tests.studio.test_package_families import (  # noqa: E402,F401
    _choose,
    _export,
    _families,
    window,
)

from packlab_core.cad_validation import validate_cad_brep  # noqa: E402
from packlab_core.geometry_adapter import TriangleMeshData  # noqa: E402
from packlab_core.label_zone import LabelZoneKind  # noqa: E402
from packlab_core.scan_master import ScanMasterRevision, mesh_sha256  # noqa: E402
from packlab_studio import package_families as pf  # noqa: E402
from packlab_studio.navigation import Route  # noqa: E402


def _bottle_scan_master(
    project_id: str,
    a: float,
    b: float,
    n: float,
    scale_state: str = "metric-unverified",
    neck: tuple[float, float] = (12.0, 12.0),
) -> ScanMasterRevision:
    """Superellipse body (half-axes a along y, b along x: long side on the mat's Y) to
    112 mm, shoulder to 136 mm, round 24 mm neck to 160 mm; rings every 2 mm."""
    count, levels = 96, 81
    vertices = []
    for level in range(levels):
        z = 2.0 * level
        f = z / 160.0
        if f < 0.7:
            aa, bb, nn = a, b, n
        elif f < 0.85:
            t = (f - 0.7) / 0.15
            aa, bb, nn = a + (neck[0] - a) * t, b + (neck[1] - b) * t, n + (2 - n) * t
        else:
            aa, bb = neck
            nn = 2.0
        for i in range(count):
            t = math.tau * i / count
            c, s = math.cos(t), math.sin(t)
            vertices.append(
                (
                    bb * math.copysign(abs(s) ** (2 / nn), s),
                    aa * math.copysign(abs(c) ** (2 / nn), c),
                    z,
                )
            )
    faces = []
    for level in range(levels - 1):
        for i in range(count):
            p, q = level * count + i, level * count + (i + 1) % count
            faces.extend(((p, q, q + count), (p, q + count, p + count)))
    mesh = TriangleMeshData(tuple(vertices), tuple(faces))
    key = f"oval-{a}-{b}-{n}" + ("" if neck == (12.0, 12.0) else f"-neck-{neck[0]}-{neck[1]}")
    revision_id = f"scan-master:{hashlib.sha256(key.encode()).hexdigest()}"
    return ScanMasterRevision(
        revision_id,
        project_id,
        mesh,
        {
            "scan_master_revision_id": revision_id,
            "project_id": project_id,
            "authority_class": "SCAN_MASTER",
            "raw_capture_revision_id": "capture-r1",
            "raw_capture_sha256": "c" * 64,
            "reconstruction_revision_id": "reconstruction-r1",
            "parent_object_geometry_revision_id": "object-r1",
            "scale_provenance_id": "scale-r1",
            "scale_state": scale_state,
            "output_geometry_sha256": mesh_sha256(mesh),
            "physical_accuracy_validation_status": "DEFERRED_OWNER_VALIDATION",
            "mold_use_authorized": False,
            "known_limitations": ["synthetic test revision"],
            "coverage_gaps": [],
            "promotion_actor": "operator-test",
            "promotion_reason": "Synthetic oval bottle.",
            "hole_report": {"parent_revision_id": "cleanup-r1"},
        },
    )


def test_oval_bottle_fit_confirm_edit_save_labels_reopen_export(window, tmp_path) -> None:  # noqa: F811
    window.new_project(tmp_path / "project", "Oval bottle")
    manager = window.project_manager
    scan = _bottle_scan_master(manager.current.project_id, 30.0, 17.0, 2.0)
    manager.persist_scan_master_revision(scan, expected_revision=manager.current.revision)
    view = _families(window)
    _choose(view, "oval_bottle", "Fit to the selected Scan Master", "captured")
    assert not hasattr(view, "confirm_shape")  # nothing for the owner to tick

    view.create_button.click()  # one press; the fit runs on a worker thread
    assert view.busy.isVisibleTo(view) and view.cancel_fit_button.isVisibleTo(view)
    view.wait_for_fit(60)
    jobs = [job for job in window.job_manager.jobs() if job.job_type == "oval-section-fit"]
    assert jobs and jobs[-1].state.value == "succeeded"
    assert "detected OVAL: 60.0 x 34.0 x 160.0 mm_unverified" in view.status.text()
    design = view.design
    assert len([j for j in window.job_manager.jobs() if j.job_type == "oval-section-fit"]) == 1
    assert design is not None, view.status.text()
    assert design.model.fitted_to_scan_master_revision_id == scan.revision_id
    assert design.model.physical_accuracy_validation_status == "DEFERRED_OWNER_VALIDATION"
    assert design.model.mold_use_authorized is False
    dims = design.overall_dimensions()  # long side rotated onto the design X axis
    assert dims["width"] == pytest.approx(60.0, abs=0.1)
    assert dims["depth"] == pytest.approx(34.0, abs=0.1)
    assert dims["height"] == pytest.approx(160.0, abs=0.1)
    evidence = next(
        item.as_dict()["value"]
        for item in design.model.parameters
        if item.parameter_id == "oval_section_fit_evidence"
    )
    assert evidence["classification"] == "OVAL"
    assert evidence["classification_source"] == {
        "source": "software_detected",
        "owner_confirmed": False,
        "actor_id": evidence["classification_source"]["actor_id"],
    }
    assert "owner_confirmed_classification" not in evidence
    assert evidence["orientation_deg"] == pytest.approx(90.0, abs=1.0)
    assert {name for name, _z0, _z1 in evidence["zones"]} >= {"body", "shoulder", "neck"}
    report = validate_cad_brep(design.part("body").representation)
    assert report.valid_closed_solid and report.solid_count == 1, report.failure_diagnostics

    view.spins["width"].setValue(64.0)
    view.spins["neck_diameter"].setValue(26.0)
    view.apply_button.click()
    edited = view.design
    assert edited.model.previous_revision_id == design.model.revision_id, view.status.text()
    assert edited.overall_dimensions()["width"] == pytest.approx(64.0, abs=0.1)
    assert edited.overall_dimensions()["depth"] == pytest.approx(34.0, abs=0.1)
    top = edited.part("body").preview.mesh.vertices
    neck = [v for v in top if v[2] > 159.9]
    assert max(v[0] for v in neck) - min(v[0] for v in neck) == pytest.approx(26.0, abs=0.6)

    view.spins["neck_diameter"].setValue(40.0)  # wider than the 34 mm depth
    view.apply_button.click()
    assert "neck diameter must be smaller" in view.status.text()
    assert view.design is edited
    view.spins["neck_diameter"].setValue(26.0)

    view.save_button.click()
    record, document = manager.selected_design_model()
    assert record["revision_id"] == edited.model.revision_id, view.status.text()
    assert record["scan_master_revision_id"] == scan.revision_id
    assert record["parent_kind"] == "CAPTURED_SCAN_MASTER"
    assert document["package_family_workflow"]["oval_section_fit"]["classification"] == "OVAL"

    labels = window.route_stack.views[Route.LABELS]
    labels.use_project_model()
    assert "Opened project Design Model" in labels.status.text(), labels.status.text()
    workbench = labels.workbench
    # Labels follow the curved oval body band (64 x 34 mm after the edit), not only the
    # flat panel: front/back along the side arc facing +/-Y, wrap all the way round.
    side = None
    for kind in (LabelZoneKind.FRONT, LabelZoneKind.BACK):
        entry = workbench.add_label_zone(workbench.suggest_label_zone(kind))
        binding = entry.metric_binding
        assert binding.mapping_mode == "PRISM_PERIMETER_WRAP"
        width, height = entry.size_mm
        assert 40.0 < width < 56.0 and height > 50.0, entry.size_mm
        side = binding.host_width_mm_unverified
        assert 70.0 < side < 85.0  # the -X .. +X side arc, longer than the 64 mm chord
    wrap = workbench.add_label_zone(workbench.suggest_label_zone(LabelZoneKind.WRAP))
    a, b = 32.0, 17.0  # Ramanujan: perimeter of the 64 x 34 ellipse
    h = ((a - b) / (a + b)) ** 2
    perimeter = math.pi * (a + b) * (1 + 3 * h / (10 + math.sqrt(4 - 3 * h)))
    assert wrap.metric_binding.host_width_mm_unverified == pytest.approx(perimeter, rel=0.01)
    assert wrap.metric_binding.host_width_mm_unverified == pytest.approx(2 * side, rel=0.02)
    svg, export = workbench.export_dieline_svg(workbench.labels[0], tmp_path)
    assert svg.read_bytes().lstrip().startswith(b"<")
    front_width = workbench.labels[0].size_mm[0]
    sidecar = json.loads(svg.with_suffix(".json").read_text(encoding="utf-8"))
    assert sidecar["dieline"]["mapping_mode"] == "PRISM_PERIMETER_WRAP"
    assert sidecar["dieline"]["width"] == pytest.approx(front_width)  # mm along the surface
    assert export.width_mm_unverified > front_width

    view.design = None
    view.open_button.click()
    assert view.design is not None and view.design.model == edited.model, view.status.text()
    steps = _export(window, tmp_path, "body", "step")
    assert steps and steps[0].read_bytes().startswith(b"ISO-10303-21")
    stls = _export(window, tmp_path, "body", "stl")
    assert stls and stls[0].stat().st_size > 1000
    assert json.loads(json.dumps(document, default=str))  # persisted record is plain JSON


def test_rounded_rectangle_and_round_scans(window, tmp_path) -> None:  # noqa: F811
    window.new_project(tmp_path / "project", "Shapes")
    project_id = window.project_manager.current.project_id
    square = pf.fit_oval_bottle_on_scan_master(
        _bottle_scan_master(project_id, 30.0, 20.0, 4.0), actor_id="owner"
    )
    assert square.extra["oval_section_fit"]["classification"] == "ROUNDED_RECTANGLE"
    assert square.overall_dimensions()["width"] == pytest.approx(60.0, abs=0.1)
    assert square.overall_dimensions()["depth"] == pytest.approx(40.0, abs=0.1)
    round_loft = pf.fit_oval_bottle_on_scan_master(
        _bottle_scan_master(project_id, 25.0, 25.0, 2.0), actor_id="owner"
    )
    assert round_loft.extra["oval_section_fit"]["classification"] == "ROUND"
    assert round_loft.overall_dimensions()["width"] == pytest.approx(50.0, abs=0.1)
    relative = _bottle_scan_master(project_id, 30.0, 17.0, 2.0, scale_state="relative")
    with pytest.raises(pf.PackageFamilyError, match="not scaled to mm"):
        pf.fit_oval_bottle_on_scan_master(relative, actor_id="owner")


def test_fit_follows_scan_master_change_and_fit_cancels(window, tmp_path) -> None:  # noqa: F811
    window.new_project(tmp_path / "project", "Oval reset")
    manager = window.project_manager
    first = _bottle_scan_master(manager.current.project_id, 30.0, 17.0, 2.0)
    manager.persist_scan_master_revision(first, expected_revision=manager.current.revision)
    view = _families(window)
    _choose(view, "oval_bottle", "Fit to the selected Scan Master", "captured")
    view.create_button.click()
    view.wait_for_fit(60)
    assert "detected OVAL" in view.status.text()
    first_design = view.design
    assert first_design is not None
    second = _bottle_scan_master(manager.current.project_id, 30.0, 20.0, 4.0)
    manager.persist_scan_master_revision(second, expected_revision=manager.current.revision)
    view.create_button.click()  # a new fit of the new Scan Master, cancelled: nothing new
    view.cancel_fit()
    view.wait_for_fit(60)
    assert view.design is None or view.design is first_design
    assert "cancelled" in view.status.text(), view.status.text()
    fits = [job for job in window.job_manager.jobs() if job.job_type == "oval-section-fit"]
    assert fits[-1].state.value == "cancelled"
    view.create_button.click()
    view.wait_for_fit(60)
    assert "detected ROUNDED_RECTANGLE" in view.status.text(), view.status.text()
    assert view.design is not None, view.status.text()
    assert view.design.model.fitted_to_scan_master_revision_id == second.revision_id


def test_neck_offset_scales_with_the_body_not_the_neck(window, tmp_path) -> None:  # noqa: F811
    window.new_project(tmp_path / "project", "Neck offset")
    scan = _bottle_scan_master(window.project_manager.current.project_id, 30.0, 17.0, 2.0)
    design = pf.fit_oval_bottle_on_scan_master(scan, actor_id="owner")
    values = dict(design.parameters)
    values["oval_sections"] = [
        [row[0], row[1] + (4.0 if row[6] == "neck" else 0.0), *row[2:]]
        for row in values["oval_sections"]
    ]
    values["width"] = 2.0 * values["width"]  # body twice as wide, neck diameter unchanged
    loft = pf._oval_spec(values).parts[0]
    top = loft.sections[-1][2]
    xs = [point.x for point in top.points]
    assert (max(xs) + min(xs)) / 2 == pytest.approx(8.0, abs=1e-6)  # offset 4 mm x 2
    assert max(xs) - min(xs) == pytest.approx(24.0, abs=1e-6)  # neck diameter kept


def test_curved_labels_read_left_to_right_in_preview_and_blender(
    window,  # noqa: F811
    tmp_path,
    monkeypatch,
) -> None:
    """Left-half-blue artwork on the curved front and back: seen from outside, the left
    half is on the viewer's left (front: +X, back: -X); Blender uses the same function."""
    from tests.studio.test_label_top_disc import _png

    from packlab_core import blender_scene_package as package
    from packlab_studio.design_workbench import DesignWorkbench, label_preview_points

    window.new_project(tmp_path / "project", "Oval labels")
    scan = _bottle_scan_master(window.project_manager.current.project_id, 31.0, 17.0, 2.0)
    design = pf.fit_oval_bottle_on_scan_master(scan, actor_id="owner")
    bench = DesignWorkbench()
    bench.open_document(json.dumps(design.as_dict(), default=str).encode())
    for kind, left_x in ((LabelZoneKind.FRONT, 1.0), (LabelZoneKind.BACK, -1.0)):
        entry = bench.add_label_zone(bench.suggest_label_zone(kind))
        assert entry.size_mm[0] == pytest.approx(49.6, abs=1.5)  # ~50 mm along the curve
        bench.import_artwork(entry, _png(200, 100), fit_mode="STRETCH")
        points, colors = label_preview_points(bench.session, entry)
        blue = colors[:, 2] > colors[:, 0]
        assert (np.sign(points[blue, 0]) == left_x).mean() > 0.95, kind
        assert (np.sign(points[~blue, 0]) == -left_x).mean() > 0.95, kind
        facing = 1.0 if kind is LabelZoneKind.FRONT else -1.0
        assert (points[:, 1] * facing > 0).all()  # on the facing side of the curved body
    monkeypatch.setenv("PACKLAB_BUILD_REVISION", "a" * 40)
    fake = tmp_path / "blender.exe"
    fake.write_bytes(b"not run")
    job = bench.prepare_mockup(tmp_path, executable=fake)
    overlays = job.package.manifest()["body"]["scene"]["overlays"]
    assert [item["mapping_mode"] for item in overlays] == ["PRISM_PERIMETER_WRAP"] * 2
    for overlay in overlays:
        assert package.artwork_viewer_orientation(overlay) == (True, True)


def test_flat_bottle_oval_neck_wider_than_body_depth_fits(window, tmp_path) -> None:  # noqa: F811
    """Owner's flat bottle: the oval neck/closure (40 x 30 mm, mean 35) is wider than the
    body's 34 mm depth along the long side, yet sits inside the body on both axes."""
    window.new_project(tmp_path / "project", "Flat bottle")
    manager = window.project_manager
    scan = _bottle_scan_master(manager.current.project_id, 30.0, 17.0, 2.0, neck=(20.0, 15.0))
    manager.persist_scan_master_revision(scan, expected_revision=manager.current.revision)
    view = _families(window)
    _choose(view, "oval_bottle", "Fit to the selected Scan Master", "captured")
    view.create_button.click()
    view.wait_for_fit(60)
    design = view.design
    assert design is not None, view.status.text()
    assert view.spins["neck_diameter"].value() > view.spins["depth"].value()
    report = validate_cad_brep(design.part("body").representation)
    assert report.valid_closed_solid and report.solid_count == 1, report.failure_diagnostics

    view.spins["neck_diameter"].setValue(60.0)  # now sticks out of the 34 mm depth
    view.apply_button.click()
    assert "neck diameter must be smaller than the body on both axes" in view.status.text()
    assert view.design is design


@pytest.mark.parametrize(
    ("a", "b", "n", "neck", "detected", "kind", "width", "depth"),
    [
        (30.0, 17.0, 2.0, (12.0, 12.0), "OVAL", "lofted", 60.0, 34.0),
        (30.0, 17.0, 2.0, (20.0, 15.0), "OVAL", "lofted", 60.0, 34.0),  # owner's flat bottle
        (30.0, 20.0, 4.0, (12.0, 12.0), "ROUNDED_RECTANGLE", "lofted", 60.0, 40.0),
        (25.0, 25.0, 2.0, (12.0, 12.0), "ROUND", None, 50.0, 50.0),
    ],
)
def test_measure_fit_is_one_press_for_any_section_shape(  # noqa: PLR0913
    window,  # noqa: F811
    tmp_path,
    a,
    b,
    n,
    neck,
    detected,
    kind,
    width,
    depth,
) -> None:
    """Measure & Design > 4. Fit Design Model: no shape choice, no confirmation tick; the
    model is saved and Labels opens it straight away."""
    window.new_project(tmp_path / "project", "Any shape")
    manager = window.project_manager
    scan = _bottle_scan_master(manager.current.project_id, a, b, n, neck=neck)
    manager.persist_scan_master_revision(scan, expected_revision=manager.current.revision)
    view = window.route_stack.views[Route.MEASURE_DESIGN]
    assert not hasattr(view, "owner_review")
    assert view.fit_button.isEnabled()

    view.fit_button.click()
    design = view.design
    assert design is not None, view.status.text()
    status = view.status.text()
    assert f"detected {detected}" in status, status
    assert "software-detected, not owner-confirmed" in status
    if kind is not None:
        assert f"{kind} section model" in status, status
    assert design.model.fitted_to_scan_master_revision_id == scan.revision_id
    assert view.diameter_mm.value() == pytest.approx(width, abs=0.6)
    assert view.depth_mm.value() == pytest.approx(depth, abs=0.6)

    record, _document = manager.selected_design_model()  # saved by the same press
    assert record["revision_id"] == design.model.revision_id, status
    labels = window.route_stack.views[Route.LABELS]
    labels.use_project_model()
    assert "Opened project Design Model" in labels.status.text(), labels.status.text()


def test_measure_fit_without_anything_to_fit_says_what_is_missing(window, tmp_path) -> None:  # noqa: F811
    window.new_project(tmp_path / "project", "Empty")
    view = window.route_stack.views[Route.MEASURE_DESIGN]
    view.fit_button.click()
    assert view.design is None
    assert "nothing to fit yet" in view.status.text(), view.status.text()


def test_labels_show_a_live_preview_of_the_open_model_and_its_zones(window, tmp_path) -> None:  # noqa: F811
    """Owner flow: one assembled scan, Fit, Labels. The 3D preview must show the model and
    every label zone, also with Part = Assembled and no Body/Closure placement."""
    window.new_project(tmp_path / "project", "Label preview")
    manager = window.project_manager
    scan = _bottle_scan_master(manager.current.project_id, 30.0, 17.0, 2.0, neck=(20.0, 15.0))
    manager.persist_scan_master_revision(scan, expected_revision=manager.current.revision)
    window.route_stack.views[Route.MEASURE_DESIGN].fit_button.click()
    labels = window.route_stack.views[Route.LABELS]
    labels.show_part("assembled")  # no closure placed: falls back to the project's model
    assert labels.workbench.session is not None, labels.status.text()
    viewer = labels.assembled_viewer
    assert viewer.isVisibleTo(labels)

    def ids() -> list[str]:
        return [item.object_id for item in viewer.service.scene.visible_objects()]

    assert ids() == ["design-model"]
    assert "0 of 0 label(s) drawn" in viewer.status.text()
    viewer.orbit(40.0, 0.0)
    camera = viewer.service.state.camera
    labels.suggest_zone()
    labels.add_zone()
    assert len(labels.workbench.labels) == 1, labels.status.text()
    assert ids() == ["design-model"]  # a zone is drawn once it has artwork
    assert "0 of 1 label(s) drawn" in viewer.status.text()
    assert viewer.service.state.camera == camera  # adding a label keeps the view
    labels.project_changed()  # a project revision bump must not close the document
    assert labels.workbench.session is not None and len(labels.workbench.labels) == 1
    assert ids() == ["design-model"]

    from tests.studio.test_labels_per_part import SVG

    artwork = tmp_path / "art.svg"
    artwork.write_bytes(SVG)
    labels.choose_artwork_path = lambda: str(artwork)
    labels.import_artwork()
    assert "Saved in the project (labels" in labels.status.text(), labels.status.text()
    assert ids() == ["design-model", "label-0"]
    assert "1 of 1 label(s) drawn" in viewer.status.text()
    assert viewer.service.state.camera == camera
    saved = manager.part_labels("assembled")
    assert saved["design_model_revision_id"] == labels.workbench.session.model.revision_id
    assert len(saved["labels"]) == 1 and saved["labels"][0]["artwork"] is not None

    entry = labels.workbench.labels[0]
    labels.show_part(None)  # the Scene selection moving on must not lose the labels
    assert len(labels.workbench.labels) == 1, labels.status.text()
    assert labels.workbench.labels[0] is entry  # same document: not reopened and rebuilt
    labels.show_part("body")  # no Body Design Model: nothing open, nothing drawn
    assert labels.workbench.session is None and ids() == []
    labels.show_part("assembled")
    assert len(labels.workbench.labels) == 1 and ids() == ["design-model", "label-0"]

    root = tmp_path / "project"
    window.close_project()
    window.open_project(root)  # labels survive closing and reopening the project
    labels = window.route_stack.views[Route.LABELS]
    labels.show_part("assembled")
    assert len(labels.workbench.labels) == 1, labels.status.text()
    assert labels.workbench.labels[0].artwork is not None

    window.new_project(tmp_path / "other", "Other")  # another project: nothing carried over
    labels.project_changed()
    assert labels.workbench.session is None
    assert [
        item.object_id for item in labels.assembled_viewer.service.scene.visible_objects()
    ] == []


def test_add_without_suggest_uses_the_suggested_front_arc(window, tmp_path) -> None:  # noqa: F811
    """Add label zone without pressing Suggest first: the oval front gets the facing arc the
    suggestion would give, not the spin boxes' whole-band default; edited spins still win."""
    window.new_project(tmp_path / "project", "Add without suggest")
    manager = window.project_manager
    scan = _bottle_scan_master(manager.current.project_id, 30.0, 17.0, 2.0)
    manager.persist_scan_master_revision(scan, expected_revision=manager.current.revision)
    window.route_stack.views[Route.MEASURE_DESIGN].fit_button.click()
    labels = window.route_stack.views[Route.LABELS]
    labels.show_part("assembled")
    assert labels.workbench.session is not None, labels.status.text()
    suggested = labels.workbench.suggest_label_zone(LabelZoneKind.FRONT)
    expected = labels.workbench.prepare_label_zone(suggested).size_mm

    labels.kind.setCurrentIndex(labels.kind.findData("front"))
    assert labels.suggestion is None
    labels.add_zone()
    front = labels.workbench.labels[-1]
    assert front.variant_id == "front", labels.status.text()
    assert front.size_mm == pytest.approx(expected, abs=0.01)
    shown = {name: spin.value() for name, spin in labels.boundary.items()}
    assert shown == pytest.approx(suggested.boundary.as_dict(), abs=1e-3)
    assert not labels.boundary_owned

    labels.kind.setCurrentIndex(labels.kind.findData("back"))
    labels.boundary["u_min"].setValue(0.4)  # the owner's own placement
    labels.boundary["u_max"].setValue(0.6)
    assert labels.boundary_owned
    labels.add_zone()
    back = labels.workbench.labels[-1]
    assert back.variant_id == "back", labels.status.text()
    assert back.size_mm[0] < 0.5 * front.size_mm[0]
