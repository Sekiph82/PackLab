"""4. Fit Design Model works out the shape on a worker thread (synthetic jar scene)."""

from __future__ import annotations

import threading
import time

import pytest
from PySide6.QtWidgets import QApplication

pytest.importorskip("open3d")
pytest.importorskip("cv2")

from tests.studio.test_measure_design import _scene, window  # noqa: E402,F401

from packlab_studio import measure_design as md  # noqa: E402
from packlab_studio.navigation import Route  # noqa: E402


def _pump(until, timeout: float = 120.0) -> None:
    deadline = time.monotonic() + timeout
    while not until():
        assert time.monotonic() < deadline, "timed out"
        QApplication.processEvents()
        time.sleep(0.01)


@pytest.fixture
def measured(window, tmp_path, monkeypatch):  # noqa: F811
    """A measured, promoted jar with Fit in background mode and a gate on the fit itself."""
    window.new_project(tmp_path / "project", "Synthetic jar")
    view = window.route_stack.views[Route.MEASURE_DESIGN]
    assert view.load(_scene(tmp_path / "scene"))
    view.isolate_button.click()
    view.bar_mm.setValue(100.0)
    view.marker_button.click()
    view.promote_button.click()
    assert view.scan_master is not None, view.status.text()
    view.background_fit = True
    gate, threads, real = threading.Event(), [], md.fit_design_automatically

    def gated(scan_master, *, actor_id):
        threads.append(threading.current_thread())
        assert gate.wait(60), "the test never released the fit"
        return real(scan_master, actor_id=actor_id)

    monkeypatch.setattr(md, "fit_design_automatically", gated)
    yield view, gate, threads
    gate.set()
    _pump(lambda: view._fit_job is None)


def test_fit_returns_at_once_and_finishes_on_the_ui_thread(window, measured) -> None:  # noqa: F811
    view, gate, threads = measured
    manager = window.project_manager
    view.fit_button.click()
    # Back at once: nothing fitted yet, and nothing may change what is being fitted.
    assert view.design is None and view._fit_job is not None
    assert "working out the shape" in view.status.text()
    busy = (view.fit_button, view.isolate_button, view.promote_button, view.measure_button)
    assert not any(button.isEnabled() for button in busy)
    _pump(lambda: threads)
    assert threads[0] is not threading.main_thread()
    view.fit_button.click()  # a disabled button does nothing; a direct call says so
    view.fit_design()
    assert "still working" in view.status.text() and len(threads) == 1
    assert manager.selected_design_model() is None
    gate.set()
    _pump(lambda: view._fit_job is None)
    assert view.design is not None, view.status.text()
    assert "Fit Design Model: " in view.status.text() and "detected" in view.status.text()
    assert manager.selected_design_model()[0]["revision_id"] == view.design.model.revision_id
    assert all(button.isEnabled() for button in busy) and view.save_button.isEnabled()
    view.fit_design()  # nothing changed: no second worker, no second revision
    assert "already fitted and saved" in view.status.text() and len(threads) == 1


def test_a_fit_that_fails_on_the_worker_is_reported_and_leaves_the_view_usable(
    measured, monkeypatch
) -> None:
    view, gate, _threads = measured

    def broken(_scan_master, *, actor_id):
        raise md.MeasureDesignError("the shape could not be worked out")

    monkeypatch.setattr(md, "fit_design_automatically", broken)
    view.fit_button.click()
    _pump(lambda: view._fit_job is None)
    assert view.status.text() == "Fit Design Model failed: the shape could not be worked out"
    assert view.design is None and view.fit_button.isEnabled() and view.promote_button.isEnabled()


def test_a_fit_for_a_scan_master_that_is_no_longer_selected_is_not_saved(window, measured) -> None:  # noqa: F811
    view, gate, threads = measured
    manager = window.project_manager
    view.fit_button.click()
    _pump(lambda: threads)
    window.undo()  # the Scan Master selection the fit was started for
    assert manager.selected_scan_master_revision_id() is None
    gate.set()
    _pump(lambda: view._fit_job is None)
    assert (
        "not used" in view.status.text() and "Press 4. Fit Design Model again" in view.status.text()
    )
    assert view.design is None and manager.selected_design_model() is None
    assert view.fit_button.isEnabled()


def test_a_fit_finishing_in_another_project_is_not_saved_there(window, measured, tmp_path) -> None:  # noqa: F811
    view, gate, threads = measured
    view.fit_button.click()
    _pump(lambda: threads)
    window.new_project(tmp_path / "other", "Another part")
    gate.set()
    _pump(lambda: view._fit_job is None)
    assert "not used" in view.status.text()
    assert view.design is None
    assert window.project_manager.selected_design_model() is None


def test_a_fit_is_not_saved_under_a_part_chosen_meanwhile(window, measured) -> None:  # noqa: F811
    """The save goes under the part on screen: a result started for one part must not land
    under another that happens to show the same Scan Master."""
    view, gate, threads = measured
    manager = window.project_manager
    view.fit_button.click()
    _pump(lambda: threads)
    view.loaded_part = "closure"
    gate.set()
    _pump(lambda: view._fit_job is None)
    assert "not used" in view.status.text() and view.design is None
    assert manager.selected_design_model() is None
    assert manager.part_design_model("closure") is None


def test_no_worker_to_be_had_leaves_the_steps_usable(measured, monkeypatch) -> None:
    view, _gate, threads = measured

    def no_thread(*_args, **_kwargs):
        raise RuntimeError("can't start new thread")

    monkeypatch.setattr(threading, "Thread", no_thread)
    view.fit_button.click()
    assert view._fit_job is None and not threads
    assert "could not start the work" in view.status.text()
    assert view.fit_button.isEnabled() and view.promote_button.isEnabled()
