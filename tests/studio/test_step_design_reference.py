"""PL-0498: an external STEP file kept with the current Design Model as reference geometry.

Uses the NIST FTC-11 fixture (written by a commercial CAD system). Passing proves the record,
the project copy and the Measure & Design wiring, not physical accuracy: the sizes are what
the file declares.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

pytest.importorskip("OCP")

from PySide6.QtWidgets import QApplication  # noqa: E402

from packlab_studio import package_families as pf  # noqa: E402
from packlab_studio.measure_view import MeasureDesignView  # noqa: E402
from packlab_studio.project import ProjectError, ProjectManager  # noqa: E402

NIST = Path(__file__).resolve().parents[1] / "fixtures" / "nist_step" / "nist_ftc_11_asme1_rb.stp"


@pytest.fixture()
def app(monkeypatch) -> QApplication:
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from packlab_studio.app import create_application

    return create_application(["packlab-test"])


def _project(tmp_path: Path, *, design: bool = True) -> ProjectManager:
    manager = ProjectManager()
    manager.new_project(tmp_path / "project", "STEP reference")
    if design:
        tube = pf.create_standalone(
            "tube",
            pf.default_parameters("tube"),
            project_id=manager.current.project_id,
            preset="",
            actor_id="owner",
        )
        manager.persist_design_model_revision(
            tube.as_dict(), expected_revision=manager.current.revision
        )
    return manager


def _view(manager: ProjectManager, chosen: Path) -> MeasureDesignView:
    view = MeasureDesignView(manager)
    view.background = False  # work runs in place: the test reads the result at once
    view._choose_step = lambda _parent: str(chosen)
    return view


def test_step_file_is_kept_with_the_current_design_model(app, tmp_path: Path) -> None:
    manager = _project(tmp_path)
    view = _view(manager, NIST)
    design_id = manager.selected_design_model()[0]["revision_id"]

    assert view.attach_step_reference(), view.status.text()

    [record] = manager.step_references()
    sha = hashlib.sha256(NIST.read_bytes()).hexdigest()
    assert record["file_sha256"] == sha
    assert record["design_model_revision_id"] == design_id
    assert record["authority_class"] == "EXTERNAL_CAD_REFERENCE"
    assert record["measured_by_packlab"] is False
    assert record["mold_use_authorized"] is False
    assert record["manufacturing_authorized"] is False
    copy = manager.layout.path("derived", f"step_references/{sha}.step")
    assert copy.read_bytes() == NIST.read_bytes()
    assert "vertices" not in record and "triangles" not in record  # mesh is not stored
    assert "not measured by PackLab" in view.status.text()
    assert "STEP reference: nist_ftc_11_asme1_rb.stp" in view.project_design.text()

    # The same file again replaces its record instead of adding a second one.
    assert view.attach_step_reference(), view.status.text()
    assert len(manager.step_references()) == 1

    # Reopened: the record and the line under the Design Model are still there.
    root = manager.layout.root
    manager.close()
    manager.open_project(root)
    assert [item["file_sha256"] for item in manager.step_references()] == [sha]
    view.refresh_project_design()
    assert "STEP reference: nist_ftc_11_asme1_rb.stp" in view.project_design.text()
    manager.close()


def test_without_a_design_model_nothing_is_read_or_stored(app, tmp_path: Path) -> None:
    manager = _project(tmp_path, design=False)
    view = _view(manager, NIST)
    view._choose_step = lambda _parent: pytest.fail("no file dialog without a Design Model")
    assert not view.attach_step_reference()
    assert "save a Design Model revision first" in view.status.text()
    assert manager.step_references() == []
    manager.close()


def test_a_bad_step_file_is_refused_and_nothing_is_stored(app, tmp_path: Path) -> None:
    manager = _project(tmp_path)
    bad = tmp_path / "bad.step"
    bad.write_text("not a STEP file", encoding="ascii")
    view = _view(manager, bad)
    view.attach_step_reference()
    assert "failed" in view.status.text()
    assert manager.step_references() == []
    assert not manager.layout.path("derived", "step_references").exists()
    manager.close()


def test_record_refuses_authority_claims_and_a_stale_design_model(tmp_path: Path) -> None:
    from packlab_core.cad_step_import import import_step_reference

    manager = _project(tmp_path)
    reference = import_step_reference(NIST)
    relative = manager.store_step_file(NIST, reference.file_sha256)
    good = {
        **reference.as_dict(),
        "artifact_path": relative,
        "design_model_revision_id": manager.selected_design_model()[0]["revision_id"],
    }
    for change in (
        {"mold_use_authorized": True},
        {"manufacturing_authorized": True},
        {"measured_by_packlab": True},
        {"authority_class": "SCAN_MASTER"},
        {"artifact_path": "derived/step_references/../x.step"},
    ):
        with pytest.raises(ProjectError, match="invalid"):
            manager.record_step_reference({**good, **change})
    with pytest.raises(ProjectError, match="Design Model changed"):
        manager.record_step_reference({**good, "design_model_revision_id": "other"})
    with pytest.raises(ProjectError, match="changed while it was being read"):
        manager.store_step_file(NIST, "0" * 64)
    assert manager.step_references() == []
    manager.record_step_reference(good)
    assert len(manager.step_references()) == 1
    manager.close()


def test_step_button_is_usable_again_after_a_background_step(app, tmp_path: Path) -> None:
    manager = _project(tmp_path)
    view = _view(manager, NIST)
    assert view.step_button.isEnabled()
    view._step = (object(), "x", lambda _r: "", "p", None)  # a step in flight
    view._sync_buttons()
    assert not view.step_button.isEnabled()
    view._step = None
    view._sync_buttons()
    assert view.step_button.isEnabled()
    manager.close()


def test_record_checks_contract_scale_sizes_copy_and_design_model(tmp_path: Path) -> None:
    from packlab_core.cad_step_import import import_step_reference

    manager = _project(tmp_path)
    reference = import_step_reference(NIST)
    relative = manager.store_step_file(NIST, reference.file_sha256)
    good = {
        **reference.as_dict(),
        "artifact_path": relative,
        "design_model_revision_id": manager.selected_design_model()[0]["revision_id"],
    }
    for change in (
        {"contract": "other"},
        {"scale_state": "METRIC_VERIFIED"},
        {"size_mm": [1.0, 2.0]},
        {"size_mm": [1.0, 2.0, float("nan")]},
        {"file_name": None},
    ):
        with pytest.raises(ProjectError, match="invalid"):
            manager.record_step_reference({**good, **change})
    copy = manager.layout.path("derived", relative.removeprefix("derived/"))
    copy.write_bytes(copy.read_bytes()[:-1])  # a damaged copy
    with pytest.raises(ProjectError, match="missing from the project or damaged"):
        manager.record_step_reference(good)
    copy.unlink()
    with pytest.raises(ProjectError, match="missing from the project"):
        manager.record_step_reference(good)
    manager.close()

    bare = _project(tmp_path / "bare", design=False)
    bare.store_step_file(NIST, reference.file_sha256)
    with pytest.raises(ProjectError, match="save a Design Model revision first"):
        bare.record_step_reference({**good, "design_model_revision_id": None})
    bare.close()


def test_status_texts_follow_the_turkish_ui(app, tmp_path: Path) -> None:
    from packlab_studio import i18n

    manager = _project(tmp_path)
    view = _view(manager, NIST)
    i18n.set_language("tr")
    try:
        assert view.attach_step_reference(), view.status.text()
        assert "Design Model ile birlikte saklandı" in view.status.text()
        assert "PackLab ölçmedi" in view.status.text()
    finally:
        i18n.set_language("en")
    manager.close()
    bare = _project(tmp_path / "bare", design=False)
    view = _view(bare, NIST)
    i18n.set_language("tr")
    try:
        assert not view.attach_step_reference()
        assert "önce bir Design Model revizyonu kaydedin" in view.status.text()
    finally:
        i18n.set_language("en")
    bare.close()


def test_a_damaged_copy_is_replaced_on_the_next_attach(tmp_path: Path) -> None:
    from packlab_core.cad_step_import import import_step_reference

    manager = _project(tmp_path)
    sha = import_step_reference(NIST).file_sha256
    relative = manager.store_step_file(NIST, sha)
    copy = manager.layout.path("derived", relative.removeprefix("derived/"))
    copy.write_bytes(copy.read_bytes()[:-5])  # left by a crash
    assert manager.store_step_file(NIST, sha) == relative
    assert copy.read_bytes() == NIST.read_bytes()
    manager.close()


def test_only_references_of_the_current_design_model_are_listed(app, tmp_path: Path) -> None:
    manager = _project(tmp_path)
    view = _view(manager, NIST)
    assert view.attach_step_reference(), view.status.text()
    # A newer Design Model revision: the file was kept with the older one, not this one.
    other = pf.create_standalone(
        "tube",
        {**pf.default_parameters("tube"), "body_length": 140.0},
        project_id=manager.current.project_id,
        preset="",
        actor_id="owner",
    )
    manager.persist_design_model_revision(
        other.as_dict(), expected_revision=manager.current.revision
    )
    view.refresh_project_design()
    assert "Project Design Model (current)" in view.project_design.text()
    assert "STEP reference:" not in view.project_design.text()
    assert len(manager.step_references()) == 1
    manager.close()
