"""PL-0523 Studio entry: Labels > Batch render SKUs; Blender is mocked, never required."""

from __future__ import annotations

import json
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication, QPushButton
from tests.core.test_blender_batch_sku_render import FakeBlender, _scene_folder

from packlab_studio import batch_render_dialog, design_workbench
from packlab_studio.app import create_application
from packlab_studio.batch_render_dialog import BatchRenderDialog
from packlab_studio.design_workbench import DesignWorkbench
from packlab_studio.jobs import JobManager
from packlab_studio.labels_view import LabelsView
from packlab_studio.navigation import Route
from packlab_studio.shell import StudioMainWindow


@pytest.fixture
def app(monkeypatch) -> QApplication:
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("PACKLAB_BUILD_REVISION", "a" * 40)
    return create_application(["packlab-batch-test"])


@pytest.fixture
def blender(tmp_path: Path, monkeypatch) -> Path:
    exe = tmp_path / "blender.exe"
    exe.write_bytes(b"fake blender")
    monkeypatch.setattr(design_workbench, "find_blender", lambda: exe)
    return exe


def _at_default_size(evidence: dict) -> dict:
    evidence["output"] |= {"width": 640, "height": 640}  # the dialog renders 640 px
    return evidence


def _dialog(app, tmp_path: Path, executor) -> tuple[BatchRenderDialog, Path]:
    answers = [
        str(_scene_folder(tmp_path / "in", "a")),
        str(_scene_folder(tmp_path / "in", "b")),
        str(tmp_path / "dam"),
    ]
    view = LabelsView(DesignWorkbench(), job_manager=JobManager())
    view.choose_directory = lambda _title: answers.pop(0)
    button = view.findChild(QPushButton, "packlab.labels.batch-render")
    assert button is not None and button.isEnabled()  # no open Design Model needed
    button.click()
    dialog = view.batch_dialog
    assert dialog is not None and dialog.isVisible()
    dialog.render_executor = executor
    for name in ("add", "add", "export"):
        dialog.findChild(QPushButton, f"packlab.batch.{name}").click()
    for row, revision in enumerate(("sku-rev-1", "sku-rev-2")):
        dialog.table.item(row, 2).setText(revision)
    dialog.presets["hand-held"].setChecked(False)
    return dialog, tmp_path / "dam"


def _finish(app, dialog: BatchRenderDialog) -> None:
    dialog.wait(30)
    app.processEvents()


def test_action_is_reachable_from_the_labels_route(app, tmp_path) -> None:
    shell = StudioMainWindow(
        packaging_library_root=tmp_path / "library", diagnostics_root=tmp_path / "diag"
    )
    try:
        shell.navigation_panel.select_route(Route.LABELS)
        labels = shell.route_stack.views[Route.LABELS]
        assert shell.route_stack.currentWidget() is labels
        button = labels.findChild(QPushButton, "packlab.labels.batch-render")
        assert button is not None and button.isEnabled()
        # Laid out on the Labels page, in the same box as Render mockup.
        box = labels.render_button.parentWidget()
        assert labels.isAncestorOf(button) and button.parentWidget() is box
        assert box.layout().indexOf(button) >= 0
    finally:
        shell.close()
        app.processEvents()


def test_batch_completes_and_reports(app, tmp_path, blender) -> None:
    fake = FakeBlender(patch=_at_default_size)
    dialog, export = _dialog(app, tmp_path, fake)
    dialog.findChild(QPushButton, "packlab.batch.run").click()
    _finish(app, dialog)
    assert dialog.batch_result is not None and dialog.batch_result["status"] == "COMPLETED"
    assert sorted(fake.calls) == ["a/shelf", "a/studio-white", "b/shelf", "b/studio-white"]
    manifest = json.loads((export / "dam_manifest.json").read_text("utf-8"))
    assert manifest["status"] == "COMPLETED" and len(manifest["renders"]) == 4
    assert "Batch COMPLETED: 4 of 4" in dialog.status.text()
    job = dialog.job_manager.jobs()[-1]  # the Jobs panel followed the renders
    assert job.progress == 1.0 and any("(4 of 4)" in line for line in job.logs)
    assert dialog.run_button.isEnabled() and not dialog.cancel_button.isEnabled()


def test_failures_are_shown_by_error_code(app, tmp_path, blender) -> None:
    dialog, _export = _dialog(
        app, tmp_path, FakeBlender(fail_preset="shelf", patch=_at_default_size)
    )
    dialog.run()
    _finish(app, dialog)
    assert dialog.batch_result["status"] == "COMPLETED_WITH_FAILURES"
    assert "blender_render_process_failed ×2" in dialog.status.text()


def test_cancel_ends_the_batch_as_cancelled(app, tmp_path, blender) -> None:
    started, release = threading.Event(), threading.Event()
    fake = FakeBlender(patch=_at_default_size)

    def slow(*args, **kwargs):
        fake(*args, **kwargs)
        started.set()
        release.wait(10)

    dialog, export = _dialog(app, tmp_path, slow)
    dialog.run()
    assert started.wait(10)
    dialog.findChild(QPushButton, "packlab.batch.cancel").click()
    release.set()
    _finish(app, dialog)
    assert dialog.batch_result["status"] == "CANCELLED"
    assert len(fake.calls) == 1  # no render started after Cancel
    assert json.loads((export / "dam_manifest.json").read_text("utf-8"))["status"] == "CANCELLED"
    assert "Batch CANCELLED" in dialog.status.text()


def test_missing_blender_shows_the_friendly_message(app, tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(design_workbench, "find_blender", lambda: None)
    fake = FakeBlender(patch=_at_default_size)
    dialog, export = _dialog(app, tmp_path, fake)
    dialog.run()
    assert "Blender 5.x was not found" in dialog.status.text()
    assert not dialog.running and fake.calls == [] and not export.exists()


def test_cancel_kills_a_running_blender_process(app, tmp_path) -> None:
    dialog = BatchRenderDialog(lambda _title: "")
    dialog._cancelled.set()
    with pytest.raises(KeyboardInterrupt):  # the core turns this into CANCELLED
        dialog._runner(["never-run"], timeout=1.0)


SLEEPER = [sys.executable, "-c", "import time; time.sleep(60)"]


def _wait_for(condition, seconds: float = 20.0) -> None:
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline
        time.sleep(0.02)


def test_cancel_kills_a_sleeping_child(app) -> None:
    dialog = BatchRenderDialog(lambda _title: "")
    outcome: list[BaseException] = []

    def work() -> None:
        try:
            dialog._runner(SLEEPER, timeout=60.0)
        except BaseException as error:
            outcome.append(error)

    dialog._thread = threading.Thread(target=work, daemon=True)
    dialog._thread.start()
    _wait_for(lambda: dialog._process is not None)
    child = dialog._process
    dialog.cancel()
    dialog._thread.join(20)
    assert child.poll() is not None  # dead
    assert len(outcome) == 1 and isinstance(outcome[0], KeyboardInterrupt)


def test_cancel_before_the_handle_is_stored_still_kills(app, monkeypatch) -> None:
    dialog = BatchRenderDialog(lambda _title: "")
    started: list[subprocess.Popen] = []
    real_popen = subprocess.Popen

    def popen(*args, **kwargs):
        process = real_popen(*args, **kwargs)
        started.append(process)
        dialog.cancel()  # lands after the launch, before the handle is stored
        return process

    monkeypatch.setattr(batch_render_dialog.subprocess, "Popen", popen)
    dialog._thread = threading.current_thread()  # counts as running
    begin = time.monotonic()
    try:
        with pytest.raises(KeyboardInterrupt):
            dialog._runner(SLEEPER, timeout=10.0)
    finally:
        if started and started[0].poll() is None:
            started[0].kill()
    assert time.monotonic() - begin < 8.0  # killed, not waited out to the timeout
    assert started[0].poll() is not None


def test_closing_the_dialog_mid_run_cancels_and_kills(app, tmp_path, blender) -> None:
    def sleeping_render(*_args, runner, **_kwargs):
        runner(SLEEPER, timeout=60.0)

    dialog, export = _dialog(app, tmp_path, sleeping_render)
    dialog.run()
    _wait_for(lambda: dialog._process is not None)
    child = dialog._process
    dialog.reject()
    _finish(app, dialog)
    assert child.poll() is not None
    assert dialog.batch_result is not None and dialog.batch_result["status"] == "CANCELLED"
    assert json.loads((export / "dam_manifest.json").read_text("utf-8"))["renders"] == []
