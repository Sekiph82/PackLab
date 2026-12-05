"""Opening a model, 1. Isolate object and 2. Scale from mat markers work on a worker thread
and finish on the UI thread (synthetic jar scene; nothing here is a physical measurement)."""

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
def page(window, tmp_path, monkeypatch):  # noqa: F811
    """Measure & Design on a new project with the steps in background mode; ``gate`` holds
    every worker at its slow call and ``threads`` says who made those calls."""
    window.new_project(tmp_path / "project", "Synthetic jar")
    view = window.route_stack.views[Route.MEASURE_DESIGN]
    view.background = True
    gate, threads = threading.Event(), []

    def gated(real):
        def call(*args, **options):
            threads.append(threading.current_thread())
            assert gate.wait(60), "the test never released the step"
            return real(*args, **options)

        return call

    for name in ("load_model", "isolate_object", "estimate_marker_scale"):
        monkeypatch.setattr(md, name, gated(getattr(md, name)))
    yield view, _scene(tmp_path / "scene"), gate, threads
    gate.set()
    _pump(lambda: view._step is None)


def _off_the_ui_thread(threads) -> bool:
    return bool(threads) and all(thread is not threading.main_thread() for thread in threads)


def test_open_isolate_and_marker_scale_run_on_a_worker(page) -> None:
    view, path, gate, threads = page
    assert view.load(path)  # True: opening
    assert view.model is None and view._step is not None  # came straight back
    assert "stays usable" in view.status.text() and "scene_dense.ply" in view.status.text()
    assert not view.fit_button.isEnabled()
    gate.set()
    _pump(lambda: view._step is None)
    assert view.model is not None and view.status.text() == "Open: loaded"
    assert "8 COLMAP cameras" in view.results.text()
    assert view.last_model() == path and view.isolate_button.isEnabled()

    gate.clear()
    view.isolate_button.click()
    assert view.isolation is None and not view.isolate_button.isEnabled()
    view.isolate()  # a second press while it works starts nothing
    view.fit_design()
    assert "still working" in view.status.text()
    gate.set()
    _pump(lambda: view._step is None)
    assert view.isolation is not None and view.status.text() == "Isolate: isolated"
    assert "Object only" in view.results.text() and view.point_a.text()

    gate.clear()
    view.bar_mm.setValue(100.0)
    view.marker_button.click()
    assert view.scale is None and "8 photos" in view.status.text()
    assert not view.promote_button.isEnabled() and not view.measure_button.isEnabled()
    gate.set()
    _pump(lambda: view._step is None)
    assert view.scale is not None and view.status.text() == "Marker scale: mat_markers"
    assert view.frame is not None and view.measure_button.isEnabled()
    assert len(threads) == 3 and _off_the_ui_thread(threads)
    view.measure_button.click()
    assert view.measurements is not None, view.status.text()


def test_a_selected_part_becomes_the_loaded_part_when_its_cloud_is_open(page) -> None:
    view, path, gate, _threads = page
    view.part_label, view.part_key, view.part_provider = "Body", "body", lambda: path
    assert view.use_latest_build()
    assert view.loaded_part is None  # not open yet
    gate.set()
    _pump(lambda: view._step is None)
    assert view.model is not None and view.loaded_part == "body"


def test_a_step_that_fails_on_the_worker_is_reported(page, monkeypatch) -> None:
    view, path, gate, _threads = page
    gate.set()
    view.load(path)
    _pump(lambda: view._step is None)

    def broken(_model, _cameras=()):
        raise md.MeasureDesignError("no support plane in this cloud")

    monkeypatch.setattr(md, "isolate_object", broken)
    view.isolate_button.click()
    _pump(lambda: view._step is None)
    assert view.status.text() == "Isolate failed: no support plane in this cloud"
    assert view.isolation is None and view.isolate_button.isEnabled()
    view.load(path.with_name("missing.ply"))
    _pump(lambda: view._step is None)
    assert "Open failed" in view.status.text() and view.model is not None


def test_a_result_for_a_project_that_was_replaced_meanwhile_is_not_used(
    window,  # noqa: F811
    page,
    tmp_path,
) -> None:
    view, path, gate, threads = page
    view.load(path)
    _pump(lambda: threads)
    window.new_project(tmp_path / "other", "Another project")
    gate.set()
    _pump(lambda: view._step is None)
    assert view.model is None and "not used - the project changed" in view.status.text()
    assert view.fit_button.isEnabled()


def test_no_worker_to_be_had_leaves_the_steps_usable(page, monkeypatch) -> None:
    view, path, _gate, threads = page

    def no_thread(*_args, **_kwargs):
        raise RuntimeError("can't start new thread")

    monkeypatch.setattr(threading, "Thread", no_thread)
    assert not view.load(path)
    assert view._step is None and not threads and "could not start" in view.status.text()
    assert view.fit_button.isEnabled()


def _measured(view, path, gate) -> None:
    gate.set()
    view.part_label, view.part_key, view.part_provider = "Body", "body", lambda: path
    view.use_latest_build()
    _pump(lambda: view._step is None)
    view.isolate()
    _pump(lambda: view._step is None)
    view.known_mm.setValue(40.0)
    view.scale_manually()
    assert view.frame is not None, view.status.text()
    gate.clear()


def test_the_open_part_stays_that_part_until_another_model_is_on_screen(page) -> None:
    view, path, gate, threads = page
    _measured(view, path, gate)
    threads.clear()
    view.reload_last()  # the body cloud is being read again
    _pump(lambda: threads)
    assert view.loaded_part == "body" and view.frame is not None
    with pytest.raises(md.MeasureDesignError, match="still working"):
        view.promotion_request("owner", "while the model is being replaced")
    view.promote()
    assert "Promote failed" in view.status.text() and view.scan_master is None
    assert not view.load(path.with_name("other.ply"))  # refused: one step at a time
    assert "still working" in view.status.text() and view.loaded_part == "body"
    gate.set()
    _pump(lambda: view._step is None)
    assert view.loaded_part is None and view.frame is None  # a raw model, freshly opened


def test_an_isolation_for_a_project_that_was_replaced_meanwhile_is_not_used(
    window,  # noqa: F811
    page,
    tmp_path,
) -> None:
    view, path, gate, threads = page
    gate.set()
    view.load(path)
    _pump(lambda: view._step is None)
    gate.clear()
    threads.clear()
    view.isolate_button.click()
    _pump(lambda: threads)
    window.new_project(tmp_path / "other", "Another project")
    gate.set()
    _pump(lambda: view._step is None)
    assert view.isolation is None and "not used - the project changed" in view.status.text()


def test_a_result_that_cannot_be_shown_leaves_the_steps_usable(page, monkeypatch) -> None:
    view, path, gate, _threads = page
    gate.set()
    view.load(path)
    _pump(lambda: view._step is None)

    def broken(_service):
        raise RuntimeError("viewer unavailable")

    monkeypatch.setattr(view, "_show", broken)
    view.isolate_button.click()
    _pump(lambda: view._step is None)
    assert view.status.text() == "Isolate failed: viewer unavailable"
    assert view.isolate_button.isEnabled() and view.fit_button.isEnabled()


def test_apply_dimensions_runs_on_a_worker_and_a_stale_result_is_not_used(
    page, monkeypatch
) -> None:
    view, path, gate, threads = page
    _measured(view, path, gate)
    gate.set()
    view.fit_design()
    _pump(lambda: view._fit_job is None and view._step is None)
    fitted = view.design
    assert isinstance(fitted, md.DesignState), view.status.text()
    gate.clear()
    threads.clear()
    real = md.edit_dimensions

    def held(*args, **options):
        threads.append(threading.current_thread())
        assert gate.wait(60), "the test never released the step"
        return real(*args, **options)

    monkeypatch.setattr(md, "edit_dimensions", held)
    view.height_mm.setValue(fitted.height + 5.0)
    target = view.height_mm.value()
    assert view.apply_dimensions()  # started; the window comes straight back
    _pump(lambda: threads)
    assert view.design is fitted and "applying the dimensions" in view.status.text()
    view.dirty = False
    drafts = []
    view.draft_changed.connect(lambda: drafts.append(view.draft()))
    assert not view.apply_button.isEnabled() and not view.save_button.isEnabled()
    gate.set()
    _pump(lambda: view._step is None)
    edited = view.design
    assert edited is not fitted and edited.height == pytest.approx(target)
    assert "not saved yet" in view.status.text() and _off_the_ui_thread(threads)
    assert view.apply_button.isEnabled() and view.dirty
    assert drafts and drafts[-1]["height_mm"] == pytest.approx(target)  # autosaved draft

    gate.clear()
    view.height_mm.setValue(edited.height + 5.0)
    assert view.apply_dimensions()
    view.design = fitted  # the Design Model on screen changed while the worker ran
    view.dirty, count = False, len(drafts)
    gate.set()
    _pump(lambda: view._step is None)
    assert view.design is fitted and "changed while the new dimensions" in view.status.text()
    assert not view.dirty and len(drafts) == count  # nothing autosaved from a stale result
