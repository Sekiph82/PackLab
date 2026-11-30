"""Opening a Design Model, restoring its labels, placing artwork and the Assembled preview
work on a worker thread and finish on the UI thread.

Synthetic nominal jars (body 50 x 85 mm, closure 15 x 90 mm, mm_unverified); nothing here
is a physical measurement.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from packlab_core.label_zone import LabelZoneKind  # noqa: E402
from packlab_studio import labels_view  # noqa: E402
from packlab_studio.design_workbench import (  # noqa: E402
    DesignWorkbench,
    load_design_model_session,
    nominal_jar_design_document,
)
from packlab_studio.labels_view import LabelsView  # noqa: E402

SVG = (
    b'<svg xmlns="http://www.w3.org/2000/svg" width="200" height="40" viewBox="0 0 200 40">'
    b'<rect width="200" height="40" fill="#d22"/>'
    b'<text x="10" y="28" font-size="20" fill="#fff">PackLab</text></svg>'
)
SIZES = {"body": (50.0, 85.0), "closure": (15.0, 90.0)}
FRAME = "part_combine_mat_frame_mm"


def _pump(until, timeout: float = 120.0) -> None:
    end = time.monotonic() + timeout
    while not until():
        assert time.monotonic() < end, "timed out"
        QApplication.processEvents()
        time.sleep(0.01)


class _Project:
    """Just enough project for the Labels page: part Design Models and label documents."""

    def __init__(self) -> None:
        self.layout = object()
        self.current = SimpleNamespace(project_id="project-1")
        self.models: dict[str, tuple[dict, dict]] = {}
        self.labels: dict[str, dict] = {}
        self.artwork: dict[str, bytes] = {}

    def part_design_model(self, part):
        return self.models.get(part)

    def part_labels(self, part):
        return self.labels.get(part)

    def read_label_artwork(self, path, _sha256):
        return self.artwork[path]

    def store_label_artwork(self, content, _media_type):
        path = f"derived/labels/{hashlib.sha256(content).hexdigest()}.svg"
        self.artwork[path] = content
        return path

    def record_part_labels(self, part, document):
        self.labels[part] = document

    def part_design_frame(self, part):
        return {
            "source_cloud_sha256": part[0] * 64,
            "source_frame": FRAME,
            "source_to_scan_master": np.eye(4).ravel().tolist(),
        }

    def add_part(self, part: str, *, labelled: bool = True) -> str:
        """Save ``part``'s jar and (``labelled``) one wrap label with artwork on it."""
        height, diameter = SIZES[part]
        document = nominal_jar_design_document(height_mm=height, diameter_mm=diameter)
        session = load_design_model_session(document)
        revision = session.model.revision_id
        record = {
            "contract": "packlab.studio-design-model-revision.v1",
            "design_model_revision_id": revision,
            "revision_history": [revision],
            "overall_dimensions_mm_unverified": {"height": height, "diameter": diameter},
            "fitted_from_scan": {"height": height, "diameter": diameter},
            "model": session.model.as_dict(),
            "revolved_fit": {
                "profile": session.profile.as_dict(),
                "operation": session.operation.as_dict(),
            },
        }
        self.models[part] = ({"revision_id": revision}, record)
        if labelled:
            bench = DesignWorkbench()
            bench.open_document(json.dumps(record).encode("utf-8"), part_name=part)
            entry = bench.add_label_zone(bench.suggest_label_zone(LabelZoneKind.WRAP))
            bench.import_artwork(entry, SVG)
            self.labels[part] = bench.label_document(part, self.store_label_artwork)
        return revision


@pytest.fixture
def page(monkeypatch):
    """A Labels page on a project with a labelled Body and Closure, background steps on.
    ``gate`` holds every worker at its first slow call; ``threads`` says who made them."""
    _app = QApplication.instance() or QApplication([])
    project = _Project()
    for part in SIZES:
        project.add_part(part)
    view = LabelsView(DesignWorkbench(), project_manager=project, project_root=lambda: None)
    view.background = True
    gate, threads = threading.Event(), []

    def gated(real):
        def call(*args, **options):
            threads.append(threading.current_thread())
            assert gate.wait(60), "the test never released the step"
            return real(*args, **options)

        return call

    for name in ("open_document", "restore_labels", "prepare_artwork"):
        monkeypatch.setattr(DesignWorkbench, name, gated(getattr(DesignWorkbench, name)))
    monkeypatch.setattr(
        labels_view, "label_preview_points", gated(labels_view.label_preview_points)
    )
    yield view, project, gate, threads
    gate.set()
    _pump(lambda: view._busy is None)


def _off_the_ui_thread(threads) -> bool:
    return bool(threads) and all(thread is not threading.main_thread() for thread in threads)


def test_a_part_opens_with_its_labels_on_a_worker(page) -> None:
    view, _project, gate, threads = page
    view.show_part("body")
    assert view._busy is not None and view.workbench.session is None  # came straight back
    assert "stays usable" in view.status.text()
    assert not view.open_button.isEnabled() and not view.project_model_button.isEnabled()
    gate.set()
    _pump(lambda: view._busy is None)
    assert _off_the_ui_thread(threads)  # CAD shape, labels and preview points: all off it
    assert view.workbench.session is not None and view.workbench.session.part_name == "body"
    assert [entry.variant_id for entry in view.workbench.labels] == ["wrap"]
    assert "1 label(s) restored" in view.status.text() and view.zones.count() == 1
    assert "1 of 1 label(s) drawn" in view.assembled_viewer.status.text()
    assert view.open_button.isEnabled() and view.import_button.isEnabled()


def test_a_part_chosen_while_another_opens_is_opened_afterwards(page) -> None:
    view, _project, gate, threads = page
    view.show_part("body")
    _pump(lambda: threads)
    view.show_part("closure")  # the body is still opening on the worker
    assert view._again and view._loaded_project_key is None
    gate.set()
    _pump(lambda: view._busy is None and view.workbench.session is not None)
    assert view.workbench.session.part_name == "closure"  # the body result was not shown
    assert "Closure: 1 label(s) restored" in view.status.text()
    assert _off_the_ui_thread(threads)


def test_a_part_without_a_model_chosen_meanwhile_keeps_its_message(page) -> None:
    view, project, gate, threads = page
    del project.models["closure"]
    view.show_part("body")
    _pump(lambda: threads)
    view.show_part("closure")
    assert "No Design Model for Closure yet" in view.status.text()
    gate.set()
    _pump(lambda: view._busy is None)
    assert view.workbench.session is None  # the body, opened meanwhile, is not shown
    assert "No Design Model for Closure yet" in view.status.text()


def test_an_open_that_fails_on_the_worker_is_reported(page) -> None:
    view, project, gate, _threads = page
    project.models["body"][1]["fitted_from_scan"]["height"] = 0.0  # unreadable revision
    gate.set()
    view.show_part("body")
    _pump(lambda: view._busy is None)
    assert "Not done" in view.status.text() and "unreadable" in view.status.text()
    assert view.workbench.session is None and view.open_button.isEnabled()


def test_artwork_is_placed_on_a_worker_and_shown_on_the_ui_thread(page, tmp_path) -> None:
    view, project, gate, threads = page
    del project.labels["body"]
    gate.set()
    view.show_part("body")
    _pump(lambda: view._busy is None)
    view.add_zone()
    _pump(lambda: view._busy is None)
    entry = view.workbench.labels[0]
    artwork = tmp_path / "front.svg"
    artwork.write_bytes(SVG)
    view.choose_artwork_path = lambda: str(artwork)
    gate.clear()
    threads.clear()
    view.import_button.click()
    assert view._busy is not None and entry.artwork is None
    assert not view.import_button.isEnabled() and not view.render_button.isEnabled()
    gate.set()
    _pump(lambda: view._busy is None)
    assert _off_the_ui_thread(threads)
    assert entry.artwork is not None and "Placed front.svg" in view.status.text()
    assert "Saved in the project" in view.status.text()
    assert project.labels["body"]["labels"][0]["artwork"] is not None
    assert "1 of 1 label(s) drawn" in view.assembled_viewer.status.text()


def test_stale_labels_are_re_applied_on_a_worker(page) -> None:
    view, project, gate, threads = page
    project.labels["body"]["design_model_revision_id"] = "design-model:older"
    gate.set()
    view.show_part("body")
    _pump(lambda: view._busy is None)
    assert "STALE" in view.status.text() and view.workbench.labels == []
    assert view.reapply_button.isEnabled()
    gate.clear()
    threads.clear()
    view.reapply_button.click()
    assert view._busy is not None and view.workbench.labels == []
    gate.set()
    _pump(lambda: view._busy is None)
    assert _off_the_ui_thread(threads)
    assert "1 label(s) re-applied" in view.status.text() and len(view.workbench.labels) == 1
    session = view.workbench.session
    assert project.labels["body"]["design_model_revision_id"] == session.model.revision_id
    assert view.stale_document is None and not view.reapply_button.isVisibleTo(view)


def test_the_assembled_preview_is_worked_out_on_a_worker(page) -> None:
    view, _project, gate, threads = page
    record = {
        "status": "placed",
        "sources": {
            part: {"cloud_sha256": part[0] * 64, "frame": FRAME} for part in ("body", "closure")
        },
        "graph": {
            "revision_id": "scan-assembly-graph:" + "a" * 64,
            "relationships": [{"closure_on_body": np.eye(4).ravel().tolist()}],
        },
    }
    view.placement_provider = lambda: ("placed", record, ())
    view.show_part("assembled")
    assert view._busy is not None and view.assembled_geometry == []
    gate.set()
    _pump(lambda: view._busy is None)
    assert _off_the_ui_thread(threads)
    shown = {object_id for object_id, _kind, _geometry in view.assembled_geometry}
    assert shown == {"body", "closure", "body-label-0", "closure-label-0"}
    assert "Assembled: Body and Closure with 2 label(s)" in view.status.text()
    threads.clear()
    view.project_changed()  # nothing changed: the cached preview, no CAD work at all
    assert view._busy is None and not threads
    assert "Assembled: Body and Closure with 2 label(s)" in view.status.text()


def test_another_part_chosen_while_assembling_wins(page) -> None:
    view, _project, gate, threads = page
    record = {
        "status": "placed",
        "sources": {
            part: {"cloud_sha256": part[0] * 64, "frame": FRAME} for part in ("body", "closure")
        },
        "graph": {
            "revision_id": "scan-assembly-graph:" + "a" * 64,
            "relationships": [{"closure_on_body": np.eye(4).ravel().tolist()}],
        },
    }
    view.placement_provider = lambda: ("placed", record, ())
    view.show_part("assembled")
    _pump(lambda: threads)
    view.show_part("body")
    gate.set()
    _pump(lambda: view._busy is None and view.workbench.session is not None)
    assert view.workbench.session.part_name == "body"
    assert view.assembled_geometry == [] or "Body: 1 label(s) restored" in view.status.text()
    assert "Body: 1 label(s) restored" in view.status.text()


def test_a_design_model_file_opens_on_a_worker(page, tmp_path) -> None:
    view, _project, gate, threads = page
    path = tmp_path / "jar.packlab-design.json"
    path.write_bytes(nominal_jar_design_document(height_mm=50.0, diameter_mm=85.0))
    view.choose_design_model_path = lambda: str(path)
    view.open_button.click()
    assert view._busy is not None and view.workbench.session is None
    gate.set()
    _pump(lambda: view._busy is None)
    assert _off_the_ui_thread(threads) and view.status.text() == "Opened jar."


def test_the_project_design_model_opens_with_its_labels_on_a_worker(page) -> None:
    view, project, gate, threads = page
    record, document = project.models["body"]
    project.selected_design_model = lambda: (record, document)
    project.has_design_model_authority = lambda: True
    project.labels["assembled"] = project.labels["body"] | {"part": "assembled"}
    view.project_root = lambda: "project"
    view.project_model_button.click()
    assert view._busy is not None and view.workbench.session is None
    view.use_project_model()  # a second press while it opens starts nothing
    assert "Still working" in view.status.text()
    gate.set()
    _pump(lambda: view._busy is None)
    assert _off_the_ui_thread(threads) and len(view.workbench.labels) == 1
    assert "Opened project Design Model" in view.status.text()
    assert "1 label(s) restored." in view.status.text()


def test_a_model_opened_for_a_project_that_was_closed_meanwhile_is_not_shown(page) -> None:
    view, project, gate, threads = page
    view.project_changed()  # the page has seen this project
    view.show_part("body")
    _pump(lambda: threads)
    project.current = SimpleNamespace(project_id="project-2")
    project.models.clear()
    project.labels.clear()
    view.project_changed()
    gate.set()
    _pump(lambda: view._busy is None)
    assert view.workbench.session is None and view.workbench.labels == []
    assert "No Design Model for Body yet" in view.status.text()


def test_a_project_change_during_a_label_step_is_looked_at_afterwards(page) -> None:
    view, project, gate, threads = page
    gate.set()
    view.show_part("body")
    _pump(lambda: view._busy is None)
    real, held = view.workbench.suggest_label_zone, threading.Event()

    def slow(kind):
        assert held.wait(60), "the test never released the step"
        return real(kind)

    view.workbench.suggest_label_zone = slow
    view.suggest_zone()
    record, document = project.models["body"]
    project.models["body"] = ({"revision_id": record["revision_id"] + "-next"}, document)
    view.project_changed()  # the body got another Design Model while Suggest is running
    assert view._again and view._busy is not None
    assert view._loaded_project_key == f"body:{record['revision_id']}"
    held.set()
    _pump(lambda: view._busy is None and not view._again)
    assert view._loaded_project_key == f"body:{record['revision_id']}-next"


def test_unreadable_saved_labels_do_not_block_a_later_open(page) -> None:
    view, project, gate, _threads = page
    gate.set()
    real = project.part_labels

    def broken(_part):
        raise RuntimeError("label document unreadable")

    project.part_labels = broken
    view.show_part("body")
    assert "Not done" in view.status.text() and view._loaded_project_key is None
    project.part_labels = real
    view.project_changed()
    _pump(lambda: view._busy is None and view.workbench.session is not None)
    assert "Body: 1 label(s) restored" in view.status.text()
