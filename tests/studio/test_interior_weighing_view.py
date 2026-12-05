"""PL-0488: Measure & Design "Interior from weighing…" on the saved Design Model.

Synthetic nominal jars (100 x 60 mm, a 1 mm PET wall worked out by hand); the weighings are
made-up numbers, so passing proves the wiring and the record, not physical accuracy.
"""

from __future__ import annotations

import math
from pathlib import Path

import pytest

pytest.importorskip("OCP")

from PySide6.QtWidgets import QApplication  # noqa: E402
from tests.studio.test_labels_per_part import _save_part_model  # noqa: E402

from packlab_studio.measure_view import MeasureDesignView  # noqa: E402
from packlab_studio.project import ProjectError, ProjectManager  # noqa: E402

RADIUS, HEIGHT = 30.0, 100.0
MOUTH = math.pi * RADIUS**2  # the flat top closing the mouth in the outer solid
WALL_AREA = 2 * math.pi * RADIUS * HEIGHT + MOUTH  # side + bottom
EMPTY_G = WALL_AREA * 1.0 / 1000 * 1.38  # 1 mm of PET
WATER_ML = (math.pi * RADIUS**2 * HEIGHT - WALL_AREA * 1.0) / 1000


@pytest.fixture()
def app(monkeypatch) -> QApplication:
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from packlab_studio.app import create_application

    return create_application(["packlab-test"])


def _project(tmp_path: Path, *parts: str) -> tuple[ProjectManager, dict[str, str]]:
    manager = ProjectManager()
    manager.new_project(tmp_path / "project", "Weighing")
    saved = {}
    for part in parts:
        height = HEIGHT if part == "body" else 15.0
        saved[part] = _save_part_model(manager, part, height=height, diameter=2 * RADIUS)
    return manager, saved


def _view(manager: ProjectManager, inputs: dict | None) -> MeasureDesignView:
    view = MeasureDesignView(manager)
    view.background = False  # work runs in place: the test reads the result at once
    view._ask_weighing = lambda _parent: inputs
    return view


def _inputs(**change) -> dict:
    return {
        "material": "PET",
        "density_g_cm3": None,
        "empty_mass_g": EMPTY_G,
        "filled_mass_g": EMPTY_G + WATER_ML * 0.998,
        **change,
    }


def test_the_body_design_model_and_two_weighings_give_the_interior(app, tmp_path) -> None:
    manager, saved = _project(tmp_path, "body", "closure")  # closure saved last: selected
    view = _view(manager, _inputs())
    assert view.interior_from_weighing(), view.status.text()

    record = manager.interior_weighing()
    assert record["design_model_revision_id"] == saved["body"]  # the Body, not the selected
    assert record["provenance"] == "DERIVED_FROM_OWNER_WEIGHING"
    assert record["mean_wall_thickness_mm"] == pytest.approx(1.0, abs=1e-3)
    assert record["inner_volume_ml"] == pytest.approx(WATER_ML, abs=1e-3)
    assert abs(record["mismatch"]) < 1e-4 and record["warnings"] == []
    assert record["inputs"]["opening_area_mm2"] == pytest.approx(MOUTH, abs=1e-2)
    assert len(record["outer_geometry_sha256"]) == 64 and len(record["record_sha256"]) == 64
    assert "DERIVED, not measured" in view.status.text() and "mean wall 1.00 mm" in (
        view.status.text()
    )
    assert "Interior from weighing" not in view.project_design.text()  # closure is shown
    manager.close()


def test_the_result_is_listed_with_its_design_model_and_reopens(app, tmp_path) -> None:
    manager, _saved = _project(tmp_path, "body")
    view = _view(manager, _inputs(material="own", density_g_cm3=1.38))
    assert view.interior_from_weighing(), view.status.text()
    assert manager.interior_weighing()["inputs"]["density_source"] == "owner"
    assert "Interior from weighing (DERIVED" in view.project_design.text()
    root = manager.layout.root
    manager.close()
    manager.open_project(root)
    view.refresh_project_design()
    assert "mean wall 1.00 mm (own, 1.38 g/cm³)" in view.project_design.text()
    manager.close()


def test_a_short_fill_is_warned_and_bad_weighings_are_refused(app, tmp_path) -> None:
    manager, _saved = _project(tmp_path, "body")
    view = _view(manager, _inputs(filled_mass_g=EMPTY_G + 0.8 * WATER_ML))
    assert view.interior_from_weighing()
    assert "⚠" in view.status.text() and "brim full" in view.status.text()
    assert manager.interior_weighing()["warnings"]

    view._ask_weighing = lambda _parent: _inputs(filled_mass_g=EMPTY_G)
    revision = manager.current.revision
    view.interior_from_weighing()  # in place: the refusal is the status
    assert "failed: fill_not_heavier" in view.status.text()
    assert manager.current.revision == revision  # nothing stored
    manager.close()


def test_without_a_design_model_or_when_cancelled_nothing_is_stored(app, tmp_path) -> None:
    manager, _saved = _project(tmp_path)
    view = _view(manager, None)
    view._ask_weighing = lambda _parent: pytest.fail("no dialog without a Design Model")
    assert not view.interior_from_weighing()
    assert "save a Design Model revision first" in view.status.text()
    _save_part_model(manager, "body", height=HEIGHT, diameter=2 * RADIUS)
    view._ask_weighing = lambda _parent: None  # Cancel
    revision = manager.current.revision
    assert not view.interior_from_weighing()
    assert manager.interior_weighing() is None and manager.current.revision == revision
    manager.close()


def test_the_record_must_be_a_derived_weighing_for_a_design_model(tmp_path) -> None:
    manager, _saved = _project(tmp_path)
    for record in (
        {"method": "caliper", "provenance": "DERIVED_FROM_OWNER_WEIGHING"},
        {"method": "kitchen_scale_water_fill_mean_wall_v1", "provenance": "MEASURED"},
        {
            "method": "kitchen_scale_water_fill_mean_wall_v1",
            "provenance": "DERIVED_FROM_OWNER_WEIGHING",
        },
    ):
        with pytest.raises(ProjectError, match="interior weighing record is invalid"):
            manager.record_interior_weighing(record)
    manager.close()


def test_a_tampered_or_foreign_record_is_refused_and_a_bad_stored_one_shows(app, tmp_path):
    manager, saved = _project(tmp_path, "body")
    view = _view(manager, _inputs())
    assert view.interior_from_weighing(), view.status.text()
    good = manager.interior_weighing()
    assert good["design_model_source"] == "body_part"
    manager.record_interior_weighing(good)  # a sealed record of this project is accepted
    for change in (
        {"mean_wall_thickness_mm": 2.0},  # the seal no longer matches
        {"design_model_revision_id": "dm-not-in-this-project"},
        {"mismatch": float("nan")},
    ):
        with pytest.raises(ProjectError, match="interior weighing record is invalid"):
            manager.record_interior_weighing({**good, **change})
    # a damaged state file must not break the page
    _, state = manager._read_authority(manager.layout)
    manager.commit_edit(
        {**state, "interior_weighing": {**good, "inner_volume_ml": None}},
        expected_revision=manager.current.revision,
    )
    view.refresh_project_design()
    assert "stored result is unreadable" in view.project_design.text()
    manager.close()
