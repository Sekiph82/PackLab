"""PL-0488 (b): Measure & Design "Match neck to catalogue…" on the saved Design Model.

Synthetic bottle profile (60 mm body, 24 mm neck 14 mm tall over a support ring) and a
made-up owner catalogue: passing proves the wiring and the record, not physical accuracy.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

pytest.importorskip("OCP")

from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402
from tests.studio.test_labels_per_part import _save_part_model  # noqa: E402

from packlab_core.design_profile import ProfilePoint  # noqa: E402
from packlab_studio import design_workbench as dw  # noqa: E402
from packlab_studio.measure_view import NECK_CATALOGUE_SETTING, MeasureDesignView  # noqa: E402
from packlab_studio.project import ProjectError, ProjectManager  # noqa: E402

# zero tangents: every span is monotone, so the profile has no overshoot
BOTTLE = tuple(
    ProfilePoint(axial, radius, 0.0)
    for axial, radius in (
        (0.0, 30.0),
        (80.0, 30.0),
        (92.0, 15.0),
        (93.0, 15.0),
        (93.5, 16.0),
        (95.5, 16.0),
        (96.0, 12.0),
        (110.0, 12.0),
    )
)
CATALOGUE = [
    {"name": "24-410", "t_diameter_mm": "24.0", "h_height_mm": "14,0", "source": "datasheet A"},
    {"name": "38-400", "t_diameter_mm": "37.6", "h_height_mm": "9.5", "source": ""},
    {"name": "", "t_diameter_mm": "", "h_height_mm": "", "source": ""},  # a blank row
]


@pytest.fixture()
def app(monkeypatch) -> QApplication:
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from packlab_studio.app import create_application

    return create_application(["packlab-test"])


def _project(tmp_path: Path, monkeypatch, *, bottle: bool) -> tuple[ProjectManager, str]:
    manager = ProjectManager()
    manager.new_project(tmp_path / "project", "Neck")
    if bottle:  # the nominal jar document, with the bottle profile in place of the straight one
        real = dw.create_design_profile
        monkeypatch.setattr(dw, "create_design_profile", lambda _points, state: real(BOTTLE, state))
    saved = _save_part_model(manager, "body", height=110.0, diameter=60.0)
    monkeypatch.undo()
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    return manager, saved


def _view(manager: ProjectManager, tmp_path: Path, rows: list | None) -> MeasureDesignView:
    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    view = MeasureDesignView(manager, settings=settings)
    view.background = False  # work runs in place: the test reads the result at once
    view._ask_neck_catalogue = lambda _parent, _stored: rows
    return view


def test_the_bottle_neck_matches_the_owner_finish_and_the_catalogue_is_kept(
    app, tmp_path, monkeypatch
) -> None:
    manager, saved = _project(tmp_path, monkeypatch, bottle=True)
    view = _view(manager, tmp_path, CATALOGUE)
    assert view.neck_button.text() == "Match neck to catalogue…"  # not 'Neck finish / closure…'
    assert view.neck_finish_match(), view.status.text()

    record = manager.neck_finish()
    assert record["design_model_revision_id"] == saved
    assert record["design_model_source"] == "body_part"
    assert record["provenance"] == "DERIVED_FROM_FITTED_DESIGN_MODEL"
    assert record["standard_table_embedded"] is False
    assert record["status"] == "matched"
    assert record["neck_t_diameter_mm"] == pytest.approx(24.0, abs=0.2)
    assert record["neck_h_height_mm"] == pytest.approx(14.2, abs=0.6)
    assert record["body_diameter_mm"] == pytest.approx(60.0, abs=0.2)
    assert [item["name"] for item in record["candidates"]] == ["24-410", "38-400"]
    assert "matches 24-410" in view.status.text() and "DERIVED" in view.status.text()
    assert "Neck finish (DERIVED" in view.project_design.text()

    kept = json.loads(view.settings.value(NECK_CATALOGUE_SETTING))
    assert [item["name"] for item in kept] == ["24-410", "38-400"]  # blank row dropped
    assert kept[0]["h_height_mm"] == 14.0 and kept[0]["source"] == "datasheet A"
    shown: list = []
    view._ask_neck_catalogue = lambda _parent, stored: shown.append(stored) or None  # Cancel
    revision = manager.current.revision
    assert not view.neck_finish_match()
    assert shown == [kept] and manager.current.revision == revision

    root = manager.layout.root
    manager.close()
    manager.open_project(root)
    view.refresh_project_design()
    assert "matches 24-410" in view.project_design.text()
    manager.close()


def test_close_finishes_are_ambiguous_and_far_ones_no_match(app, tmp_path, monkeypatch) -> None:
    manager, _saved = _project(tmp_path, monkeypatch, bottle=True)
    close = [
        {"name": "A", "t_diameter_mm": "24.0", "h_height_mm": "14.2", "source": ""},
        {"name": "B", "t_diameter_mm": "24.1", "h_height_mm": "14.3", "source": ""},
    ]
    view = _view(manager, tmp_path, close)
    assert view.neck_finish_match(), view.status.text()
    assert manager.neck_finish()["status"] == "ambiguous"
    assert "ambiguous: A or B" in view.status.text()

    view._ask_neck_catalogue = lambda _parent, _stored: CATALOGUE[1:]
    assert view.neck_finish_match(), view.status.text()
    assert manager.neck_finish()["status"] == "no_match"
    assert "no finish in your catalogue" in view.status.text() and "38-400" in view.status.text()
    manager.close()


def test_a_jar_without_a_neck_and_bad_rows_are_refused(app, tmp_path, monkeypatch) -> None:
    manager, _saved = _project(tmp_path, monkeypatch, bottle=False)
    view = _view(manager, tmp_path, CATALOGUE)
    revision = manager.current.revision
    view.neck_finish_match()  # in place: the refusal is the status
    assert "failed: no_narrow_neck" in view.status.text()
    assert manager.neck_finish() is None and manager.current.revision == revision

    view.settings.remove(NECK_CATALOGUE_SETTING)
    for rows in (
        [{"name": "x", "t_diameter_mm": "abc", "h_height_mm": "10", "source": ""}],
        [{"name": "", "t_diameter_mm": "24", "h_height_mm": "10", "source": ""}],
        [{"name": "x", "t_diameter_mm": "-1", "h_height_mm": "10", "source": ""}],
        [],
    ):
        view._ask_neck_catalogue = lambda _parent, _stored, rows=rows: rows
        view.neck_finish_match()
        assert "failed: catalogue_e" in view.status.text(), view.status.text()
        assert view.settings.value(NECK_CATALOGUE_SETTING) is None
    assert manager.current.revision == revision
    manager.close()


def test_without_a_design_model_there_is_no_dialog(app, tmp_path) -> None:
    manager = ProjectManager()
    manager.new_project(tmp_path / "project", "Neck")
    view = _view(manager, tmp_path, None)
    view._ask_neck_catalogue = lambda *_args: pytest.fail("no dialog without a Design Model")
    assert not view.neck_finish_match()
    assert "save a Design Model revision first" in view.status.text()
    manager.close()


def test_a_tampered_or_foreign_record_is_refused_and_a_bad_stored_one_shows(
    app, tmp_path, monkeypatch
) -> None:
    manager, _saved = _project(tmp_path, monkeypatch, bottle=True)
    view = _view(manager, tmp_path, CATALOGUE)
    assert view.neck_finish_match(), view.status.text()
    good = manager.neck_finish()
    manager.record_neck_finish(good)  # a sealed record of this project is accepted
    for change in (
        {"neck_t_diameter_mm": 28.0},  # the seal no longer matches
        {"design_model_revision_id": "dm-not-in-this-project"},
        {"status": "measured"},
        {"provenance": "MEASURED"},
        {"tolerance_t_mm": float("nan")},
    ):
        with pytest.raises(ProjectError, match="neck finish record is invalid"):
            manager.record_neck_finish({**good, **change})
    _, state = manager._read_authority(manager.layout)
    manager.commit_edit(
        {**state, "neck_finish_match": {**good, "candidates": []}},
        expected_revision=manager.current.revision,
    )
    view.refresh_project_design()
    assert "Neck finish: the stored result is unreadable." in view.project_design.text()
    manager.close()
