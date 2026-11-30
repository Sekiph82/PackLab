"""Suggest zone and Add label zone work on a worker thread and finish on the UI thread.

Synthetic nominal jar (50 x 85 mm, mm_unverified); nothing here is a physical measurement.
"""

from __future__ import annotations

import os
import threading
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from packlab_studio.design_workbench import (  # noqa: E402
    DesignWorkbench,
    nominal_jar_design_document,
)
from packlab_studio.labels_view import LabelsView  # noqa: E402


def _pump(until, timeout: float = 120.0) -> None:
    end = time.monotonic() + timeout
    while not until():
        assert time.monotonic() < end, "timed out"
        QApplication.processEvents()
        time.sleep(0.01)


@pytest.fixture
def labels(monkeypatch):
    """A Labels page with a jar open, background steps on, and a gate on the slow calls."""
    _app = QApplication.instance() or QApplication([])
    workbench = DesignWorkbench()
    workbench.open_document(nominal_jar_design_document(height_mm=50.0, diameter_mm=85.0))
    view = LabelsView(workbench)
    view.background = True
    view.kind.setCurrentIndex(view.kind.findData("wrap"))
    gate, threads = threading.Event(), []
    suggest, prepare = workbench.suggest_label_zone, workbench.prepare_label_zone

    def gated(real):
        def call(*args, **options):
            threads.append(threading.current_thread())
            assert gate.wait(60), "the test never released the step"
            return real(*args, **options)

        return call

    monkeypatch.setattr(workbench, "suggest_label_zone", gated(suggest))
    monkeypatch.setattr(workbench, "prepare_label_zone", gated(prepare))
    yield view, gate, threads
    gate.set()
    _pump(lambda: view._busy is None)


def test_suggest_returns_at_once_and_finishes_on_the_ui_thread(labels) -> None:
    view, gate, threads = labels
    view.suggest_button.click()
    assert view._busy is not None and view.suggestion is None  # the click came back
    assert "stays usable" in view.status.text()
    assert not view.suggest_button.isEnabled() and not view.add_zone_button.isEnabled()
    _pump(lambda: threads)
    assert threads[0] is not threading.main_thread()
    view.suggest_zone()  # a second press while busy starts nothing
    assert "Still working" in view.status.text()
    assert not view.open_button.isEnabled() and not view.project_model_button.isEnabled()
    gate.set()
    _pump(lambda: view._busy is None)
    assert len(threads) == 1
    assert view.suggestion is not None and "Suggested" in view.status.text()
    assert view.suggest_button.isEnabled() and view.add_zone_button.isEnabled()
    assert view.open_button.isEnabled() and view.project_model_button.isEnabled()


def test_add_builds_the_zone_on_a_worker_and_adds_it_on_the_ui_thread(labels) -> None:
    view, gate, threads = labels
    view.variant.setText("wrap-a")
    view.add_zone_button.click()
    assert view._busy is not None and view.workbench.labels == []
    gate.set()
    _pump(lambda: view._busy is None)
    assert all(thread is not threading.main_thread() for thread in threads) and threads
    assert [entry.variant_id for entry in view.workbench.labels] == ["wrap-a"]
    assert "Added wrap-a" in view.status.text() and view.zones.count() == 1


def test_a_zone_for_a_model_that_was_replaced_meanwhile_is_not_added(labels) -> None:
    view, gate, threads = labels
    view.add_zone_button.click()
    _pump(lambda: threads)
    # the same jar opened again: same revision id, but another session and an empty list
    view.workbench.open_document(nominal_jar_design_document(height_mm=50.0, diameter_mm=85.0))
    gate.set()
    _pump(lambda: view._busy is None)
    assert view.workbench.labels == [] and "Not done" in view.status.text()
    assert "Design Model changed" in view.status.text()
    assert view.add_zone_button.isEnabled()


def test_a_step_that_fails_on_the_worker_is_reported(labels, monkeypatch) -> None:
    view, gate, _threads = labels

    def broken(_kind):
        raise RuntimeError("no label region on this shape")

    monkeypatch.setattr(view.workbench, "suggest_label_zone", broken)
    view.suggest_button.click()
    _pump(lambda: view._busy is None)
    assert "Not done" in view.status.text() and "no label region" in view.status.text()
    assert view.suggest_button.isEnabled()


def test_no_worker_to_be_had_leaves_the_buttons_usable(labels, monkeypatch) -> None:
    view, _gate, threads = labels

    def no_thread(*_args, **_kwargs):
        raise RuntimeError("can't start new thread")

    monkeypatch.setattr(threading, "Thread", no_thread)
    view.suggest_button.click()
    assert view._busy is None and not threads and "Not done" in view.status.text()
    assert view.suggest_button.isEnabled() and view.add_zone_button.isEnabled()


def test_a_zone_is_not_added_to_a_label_list_that_was_replaced_meanwhile(labels) -> None:
    """Re-apply/restore replace the list on the same model: a zone built for the old list
    must not turn up in the new one."""
    view, gate, threads = labels
    view.add_zone_button.click()
    _pump(lambda: threads)
    view.workbench.labels = []  # what Re-apply labels does before restoring
    gate.set()
    _pump(lambda: view._busy is None)
    assert view.workbench.labels == [] and "Design Model changed" in view.status.text()
