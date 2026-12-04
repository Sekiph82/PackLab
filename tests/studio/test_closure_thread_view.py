"""PL-0524 Neck finish / closure dialog in Measure & Design (offscreen Qt).

Values are entered fixture values on the synthetic revolve fixture; passing proves the
wiring and refusal display, not physical accuracy.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication
from tests.core.test_closure_thread_profile import CAP, FINISH, _attach
from tests.core.test_design_control_point_edits import _edit_profile
from tests.core.test_revolved_design_model import _build as build_revolve

from packlab_core.design_control_point_edits import ControlPointAction
from packlab_core.design_dimensions import DimensionAxis, create_overall_dimensions_revision
from packlab_core.design_operations import create_revolve_operation
from packlab_core.design_profile import ProfilePoint
from packlab_studio import measure_design as md
from packlab_studio.closure_thread_view import ClosureThreadDialog
from packlab_studio.measure_view import MeasureDesignView


@pytest.fixture()
def app(monkeypatch) -> QApplication:
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from packlab_studio.app import create_application

    return create_application(["packlab-test"])


def _state(revolved) -> md.DesignState:
    """Like the Studio fit: overall dimensions as a revision on top of the revolve."""
    model = create_overall_dimensions_revision(
        revolved.model,
        height=20.0,
        width=2.8,
        depth=2.8,
        proportional_groups=((DimensionAxis.WIDTH, DimensionAxis.DEPTH),),
        actor_id="owner",
        reason="Overall dimensions from the fitted revolve.",
        created_at_utc="2026-12-04T10:00:00Z",
    )
    history = (revolved.model.revision_id, model.revision_id)
    return md.DesignState(revolved, model, 20.0, 2.8, 20.0, 2.8, history)


def _fill(dialog: ClosureThreadDialog, finish=FINISH, cap=CAP) -> None:
    for name, spin in dialog.finish.items():
        spin.setValue(getattr(finish, name))
    dialog.starts.setValue(finish.starts)
    if cap is not None:
        dialog.cap_box.setChecked(True)
        for name, spin in dialog.cap.items():
            spin.setValue(getattr(cap, name))


def test_section_is_reachable_from_measure_design_and_valid_input_attaches(
    app, tmp_path: Path
) -> None:
    view = MeasureDesignView()
    assert not view.closure_button.isEnabled()  # no revolved Design Model yet
    revolved = build_revolve()[-1]
    view._adopt(_state(revolved))
    view._sync_buttons()
    assert view.closure_button.isEnabled()
    view.closure_button.click()
    dialog = view.closure_dialog
    assert isinstance(dialog, ClosureThreadDialog)
    assert "mm_unverified, not for mould use" in dialog.unverified.text()
    assert not dialog.export_button.isEnabled()  # nothing attached yet
    _fill(dialog)
    dialog.attach_button.click()
    text = dialog.outcome.text()
    assert "Fit status: CLEARANCE" in text
    assert "metric_unverified_until_measured" in text
    assert "Stale codes: none" in text
    assert "mm_unverified, not for mould use" in text
    # The view adopted the new revision (unsaved) on top of the previous one.
    assert view.design.model.revision_id == dialog.attachment.model.revision_id
    assert view.design.model.previous_revision_id == view.design.history[-2]
    assert view.design.history[-1] == view.design.model.revision_id
    assert view.dirty and "not for mould use" in view.status.text()
    # Export writes STEP + GLB + JSON into the chosen folder.
    dialog.choose_directory = lambda _title: str(tmp_path)
    dialog.export_button.click()
    assert "Exported: closure-thread.step" in dialog.outcome.text(), dialog.outcome.text()
    assert sorted(path.suffix for path in tmp_path.iterdir()) == [".glb", ".json", ".step"]
    dialog.close()


def test_invalid_input_and_cap_problems_show_the_codes(app) -> None:
    dialog = ClosureThreadDialog(_state(build_revolve()[-1]), "owner", lambda _t: "")
    _fill(dialog, cap=None)
    dialog.finish["e_diameter"].setValue(FINISH.t_diameter)  # no thread depth
    dialog.attach_button.click()
    assert dialog.outcome.text().startswith("Refused: thread_depth_must_be_positive")
    assert dialog.attachment is None
    dialog.finish["e_diameter"].setValue(FINISH.e_diameter)
    _fill(dialog, cap=replace(CAP, pitch=0.5))
    dialog.attach_button.click()
    assert "Fit status: PITCH_MISMATCH" in dialog.outcome.text()
    assert "closure_fit_pitch_mismatch" in dialog.outcome.text()


def test_attach_builds_on_a_dimension_edited_revision(app) -> None:
    state = md.edit_dimensions(
        _state(build_revolve()[-1]), height=21.0, diameter=2.8, actor_id="owner"
    )
    dialog = ClosureThreadDialog(state, "owner", lambda _t: "")
    _fill(dialog)
    dialog.attach_button.click()
    assert dialog.attachment is not None, dialog.outcome.text()
    assert dialog.design.model.previous_revision_id == state.model.revision_id
    assert dialog.design.height == 21.0  # the edit is kept, not replaced by the fit


def test_stale_codes_are_displayed_after_the_neck_changes(app) -> None:
    revolved, attached = _attach()
    profile_feature, axis_feature = (
        next(f.feature_id for f in revolved.model.features if f.semantic_key == key)
        for key in ("fitted-profile", "principal-axis-z")
    )
    operation = create_revolve_operation(
        attached.model,
        revolved.profile,
        profile_feature_id=profile_feature,
        axis_feature_id=axis_feature,
        axis_origin=(0.0, 0.0, 0.0),
        axis_direction=(0.0, 0.0, 1.0),
        angle_degrees=360.0,
    )
    edit = _edit_profile(
        attached.model,
        revolved.profile,
        operation,
        ControlPointAction.MOVE,
        13,
        ProfilePoint(12.75, 1.6),
    )
    edited = replace(
        revolved,
        model=edit.model,
        profile=edit.profile,
        operation=edit.operation,
        preview=edit.preview,
    )
    dialog = ClosureThreadDialog(_state(edited), "owner", lambda _t: "")
    assert "Stale codes: closure_thread_neck_geometry_changed" in dialog.outcome.text()
    assert dialog.finish["pitch"].value() == pytest.approx(FINISH.pitch)  # prefilled
    dialog.cap_box.setChecked(False)
    dialog.attach_button.click()  # re-attaching on the edited neck clears the stale state
    text = dialog.outcome.text()
    assert "closure_thread_neck_geometry_changed" in text  # reported among review codes
    assert "Stale codes: none" in text


def test_turkish_strings_exist_for_the_section(app) -> None:
    from packlab_studio import i18n

    for key in (
        "Neck finish / closure…",
        "mm_unverified, not for mould use",
        "Attach to Design Model",
        "Stale codes: ",
        "Refused: ",
        "Export thread geometry (STEP + GLB)…",
    ):
        assert key in i18n.TURKISH, key
    assert "mm_unverified" in i18n.TURKISH["mm_unverified, not for mould use"]
