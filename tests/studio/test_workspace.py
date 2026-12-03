from __future__ import annotations

from packlab_studio.app import create_application
from packlab_studio.shell import StudioMainWindow
from packlab_studio.workspace import DockId, WorkspaceName


def test_default_dock_inventory_and_stable_object_names(monkeypatch) -> None:
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = create_application(["packlab-workspace-test"])
    window = StudioMainWindow()
    window.show()
    app.processEvents()
    assert set(window.workspace.docks) == set(DockId)
    assert {dock.objectName() for dock in window.workspace.docks.values()} == {
        item.value for item in DockId
    }
    assert len(window.findChildren(type(next(iter(window.workspace.docks.values()))))) == len(
        DockId
    )
    window.close()
    app.processEvents()


def test_show_hide_move_and_deterministic_reset(monkeypatch) -> None:
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = create_application(["packlab-workspace-state-test"])
    window = StudioMainWindow()
    window.show()
    app.processEvents()
    scene = window.workspace.docks[DockId.SCENE]
    scene.hide()
    window.workspace.reset_to_default(WorkspaceName.SETTINGS)
    assert not scene.isVisible()
    # PL-0464: empty Scene/Properties/Logs docks are hidden by default; Jobs stays.
    assert not window.workspace.docks[DockId.PROPERTIES].isVisible()
    scene.show()
    window.workspace.reset_to_default(WorkspaceName.LIBRARY)
    assert not scene.isVisible()
    assert not window.workspace.docks[DockId.LOGS].isVisible()
    assert not window.workspace.docks[DockId.JOBS].isVisible()  # shows itself while a job runs
    assert window.workspace.docks[DockId.SCENE].objectName() == DockId.SCENE.value
    window.close()
    app.processEvents()


def _workspace_window(monkeypatch, *, show: bool = True):  # noqa: ANN202
    from PySide6.QtWidgets import QLabel, QMainWindow

    from packlab_studio.jobs import JobManager
    from packlab_studio.workspace import WorkspaceManager

    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = create_application(["packlab-jobs-band-test"])
    window = QMainWindow()
    window.setCentralWidget(QLabel("x"))
    jobs = JobManager()
    workspace = WorkspaceManager(window, job_manager=jobs)
    if show:
        window.show()
        app.processEvents()
    return app, window, jobs, workspace


def test_jobs_reopened_from_view_during_a_job_stays_after_it(monkeypatch) -> None:
    app, window, jobs, workspace = _workspace_window(monkeypatch)
    dock = workspace.docks[DockId.JOBS]
    job = jobs.create("Build model", "build", job_id="job-1")
    jobs.start(job.job_id)
    app.processEvents()
    assert dock.isVisible()  # shown for the job
    dock.close()
    dock.toggleViewAction().trigger()  # the owner opens it again from View
    jobs.succeed(job.job_id)
    app.processEvents()
    assert dock.isVisible()
    window.close()


def test_jobs_opened_before_the_window_shows_is_the_owners(monkeypatch) -> None:
    app, window, jobs, workspace = _workspace_window(monkeypatch, show=False)
    dock = workspace.docks[DockId.JOBS]
    dock.show()  # a restored layout or the owner's choice, before the window shows
    job = jobs.create("Build model", "build", job_id="job-1")
    jobs.start(job.job_id)
    window.show()
    app.processEvents()
    jobs.succeed(job.job_id)
    app.processEvents()
    assert dock.isVisible()
    window.close()
