"""Stable, route-independent QMainWindow dock topology."""

from __future__ import annotations

from enum import StrEnum

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDockWidget, QLabel, QMainWindow, QPushButton

from .i18n import tr
from .jobs import JobManager, JobPanel

QWIDGETSIZE_MAX = 16777215


class DockId(StrEnum):
    SCENE = "packlab.dock.scene"
    PROPERTIES = "packlab.dock.properties"
    JOBS = "packlab.dock.jobs"
    LOGS = "packlab.dock.logs"


class WorkspaceName(StrEnum):
    LIBRARY = "library"
    CAPTURE_INBOX = "capture-inbox"
    RECONSTRUCTION = "reconstruction"
    EDITOR = "editor"
    SETTINGS = "settings"


# Nothing is docked by default: Jobs shows itself while a job runs, Properties/Logs are reachable
# from View, and Scene / Objects is its own screen.
DEFAULT_VISIBLE_DOCKS: frozenset[DockId] = frozenset()


class WorkspaceManager:
    """Owns dock instances and their stable saveState/restoreState identity."""

    def __init__(self, window: QMainWindow, *, job_manager: JobManager | None = None) -> None:
        self.window = window
        self.job_manager = job_manager
        self._docks: dict[DockId, QDockWidget] = {}
        self._jobs_shown_for_a_job = False
        self._create_docks()
        self.reset_to_default(WorkspaceName.LIBRARY)
        # opened (or reopened during a job) from View: the owner's, not the job's
        self._docks[DockId.JOBS].toggleViewAction().triggered.connect(
            lambda _checked: self.keep_jobs_dock()
        )
        if job_manager is not None:
            job_manager.job_added.connect(self.update_jobs_dock)
            job_manager.job_changed.connect(self.update_jobs_dock)
            job_manager.history_changed.connect(self.update_jobs_dock)
        # Status bar: running jobs at a glance; a click shows or hides the Jobs panel.
        self.jobs_status = QPushButton(window)
        self.jobs_status.setObjectName("packlab.status.jobs")
        self.jobs_status.setFlat(True)
        self.jobs_status.setToolTip(tr("Show or hide the Jobs panel."))
        self.jobs_status.clicked.connect(self._docks[DockId.JOBS].toggleViewAction().trigger)
        window.statusBar().addPermanentWidget(self.jobs_status)
        self.update_jobs_dock()

    @property
    def docks(self) -> dict[DockId, QDockWidget]:
        return dict(self._docks)

    def _create_docks(self) -> None:
        specs = {
            DockId.SCENE: ("Scene / Objects", Qt.DockWidgetArea.LeftDockWidgetArea),
            DockId.PROPERTIES: ("Properties / Inspector", Qt.DockWidgetArea.RightDockWidgetArea),
            DockId.JOBS: ("Jobs / Activity", Qt.DockWidgetArea.BottomDockWidgetArea),
            DockId.LOGS: ("Logs", Qt.DockWidgetArea.BottomDockWidgetArea),
        }
        for dock_id, (title, area) in specs.items():
            dock = QDockWidget(tr(title), self.window)
            dock.setObjectName(dock_id.value)
            dock.setAllowedAreas(
                Qt.DockWidgetArea.LeftDockWidgetArea
                | Qt.DockWidgetArea.RightDockWidgetArea
                | Qt.DockWidgetArea.BottomDockWidgetArea
            )
            dock.setWidget(
                JobPanel(self.job_manager)
                if dock_id is DockId.JOBS and self.job_manager is not None
                else QLabel(tr(title))
            )
            self.window.addDockWidget(area, dock)
            self._docks[dock_id] = dock

    def reset_to_default(self, workspace: WorkspaceName | str) -> None:
        WorkspaceName(workspace)  # validated; every workspace shares one sane default now
        for dock_id, dock in self._docks.items():
            dock.setVisible(dock_id in DEFAULT_VISIBLE_DOCKS)
        self._restore_default_areas()

    def set_project_available(self, available: bool) -> None:
        # Visibility is the user's View-menu choice; only enablement follows the project.
        for dock_id in (DockId.SCENE, DockId.PROPERTIES):
            self._docks[dock_id].setEnabled(available)

    def update_jobs_dock(self, _job_id: str | None = None) -> None:
        """Compact (about two rows) while idle; grows and shows itself when a job runs."""
        dock = self._docks[DockId.JOBS]
        panel = dock.widget()
        active = len(self.job_manager.active_jobs()) if self.job_manager is not None else 0
        row = panel.fontMetrics().height() + 6
        text = "{count} job running" if active == 1 else "{count} jobs running"
        self.jobs_status.setText(tr(text).format(count=active))
        self.jobs_status.setVisible(bool(active))
        if active:
            dock.setWindowTitle(tr("Jobs ({count} running)").format(count=active))
            panel.setMinimumHeight(row * 4)
            panel.setMaximumHeight(QWIDGETSIZE_MAX)
            if dock.isHidden():  # isVisible() is False for every dock before the window shows
                dock.show()
                self._jobs_shown_for_a_job = True
        else:
            dock.setWindowTitle(tr("Jobs (idle)"))
            panel.setMinimumHeight(0)
            panel.setMaximumHeight(row * 2 + 4)
            if self._jobs_shown_for_a_job:  # no empty band once the job that showed it ends
                dock.hide()
                self._jobs_shown_for_a_job = False

    def keep_jobs_dock(self) -> None:
        """The owner wants Jobs open: the end of a job no longer hides it."""
        self._jobs_shown_for_a_job = False

    def _restore_default_areas(self) -> None:
        self.window.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self._docks[DockId.SCENE])
        self.window.addDockWidget(
            Qt.DockWidgetArea.RightDockWidgetArea, self._docks[DockId.PROPERTIES]
        )
        self.window.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, self._docks[DockId.JOBS])
        self.window.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, self._docks[DockId.LOGS])
