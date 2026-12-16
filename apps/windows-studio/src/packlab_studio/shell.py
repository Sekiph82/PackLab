"""Minimal production Studio shell; domain services are injected later."""

from __future__ import annotations

import json
import zipfile
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict, replace
from datetime import datetime
from functools import partial
from pathlib import Path

from PySide6.QtCore import QByteArray, QPoint, QSettings, QStandardPaths, Qt, QTimer
from PySide6.QtGui import QActionGroup, QCloseEvent, QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .appearance import APPEARANCE_KEY, APPEARANCES, apply_appearance, normalize_appearance
from .autosave import AutosaveService
from .branding import application_icon, set_window_taskbar_identity
from .build_model import (
    BuildBackend,
    BuildModelController,
    BuildModelError,
    BuildModelView,
    BuildResult,
)
from .capture_inbox import CaptureInboxView
from .capture_station_view import CaptureStationView
from .design_workbench import DesignWorkbench
from .diagnostics import DiagnosticBundle, DiagnosticsBundleService
from .engineering_export import (
    DesignModelExportSource,
    DestinationProvider,
    EngineeringExportView,
    ExportSourceKind,
)
from .history import Operation
from .i18n import LANGUAGES, SETTINGS_KEY, set_language, tr, translate_widget_tree
from .jobs import JobManager
from .labels_view import LabelsView, install_design_workbench
from .mask_correction import MaskCorrectionView
from .measure_view import MeasureDesignView
from .model_viewer import ModelViewerView
from .navigation import (
    NavigationController,
    NavigationPanel,
    PageHeader,
    Route,
    RouteStack,
    ScanMasterEditorView,
    SettingsView,
)
from .package_families_view import PackageFamiliesView
from .packaging_library_audit import PackagingLibraryAuditStore
from .packaging_library_browser import (
    LibraryRelatedRecord,
    LinkedProjectRevision,
    PackagingLibraryBrowserService,
    ProjectPreviewResolution,
)
from .preferences import (
    DEFAULT_GEOMETRY,
    PreferencesStore,
    WindowPreferences,
    documents_folder,
    sanitize_geometry,
)
from .project import ProjectManager
from .project_parts import ScenePanel
from .receiver_session import ReceiverSession
from .recovery import RecoveryItem, RecoveryManager, RecoveryStatus
from .scan_delete import BUSY_JOB_TYPES, ScanDeleter, scan_builds
from .scan_master_promotion import ScanMasterPromotionAction, ScanMasterPromotionRequest
from .shutdown import ShutdownCoordinator
from .version import current_build_info
from .warehouse_view import WarehouseView
from .workspace import DockId, WorkspaceManager

AUTOSAVE_DRAFT_JOB = "autosave-design-draft"
AUTOSAVE_DRAFT_PATH = "autosave/design-model-draft.json"
AUTOSAVE_DELAY_MS = 2000
_POINTER_LABELS = {
    "active_design_model_revision_id": "Design Model",
    "active_scan_master_revision_id": "Scan Master",
    "selected_part": "Part selection",
}
_RECOVERY_LABELS = {AUTOSAVE_DRAFT_JOB: "Unsaved Design Model edits (autosaved draft)"}
# Restored geometry is the client area; keep room for the title bar and frame on screen (F5).
_FRAME_TOP, _FRAME_EDGE = 40, 8
_OPEN_PROJECT_HELP = (
    "Choose File > Open Project… and pick the project folder (the one that contains "
    "raw, working and .packlab-layout.json). If the folder is on a removable or network "
    "drive, connect it first."
)


def project_display_name(root: str | Path) -> str:
    """The project name from working/project.json; the folder name when unreadable (F6)."""

    try:
        value = json.loads((Path(root) / "working" / "project.json").read_text(encoding="utf-8"))
        name = value.get("name") if isinstance(value, dict) else None
    except (OSError, ValueError):
        name = None
    return name if isinstance(name, str) and name.strip() else Path(root).name or str(root)


class RecoveryDialog(QDialog):
    """Shown on open when the last session ended uncleanly; one Accept/Discard per item."""

    def __init__(self, window: StudioMainWindow) -> None:
        super().__init__(window)
        self.setObjectName("packlab.dialog.recovery")
        self.setWindowTitle("Recover after an unexpected exit")
        self.setModal(True)
        grid = QGridLayout(self)
        grid.addWidget(
            QLabel("PackLab did not close cleanly last time. Recover or discard each item:"),
            0,
            0,
            1,
            3,
        )
        self.buttons: dict[str, tuple[QPushButton, QPushButton]] = {}
        for row, item in enumerate(window.recovery_items, 1):
            label = _RECOVERY_LABELS.get(item.job_id, f"Job {item.job_id}")
            grid.addWidget(QLabel(f"{label}\n{item.status.value}: {item.reason}"), row, 0)
            accept = QPushButton("Recover" if item.job_id == AUTOSAVE_DRAFT_JOB else "Accept")
            discard = QPushButton("Discard")
            if item.status is RecoveryStatus.INVALID:  # changed/missing: Discard only
                accept.setText("Invalid")
                accept.setEnabled(False)
            accept.setObjectName(f"packlab.recovery.accept.{item.item_id}")
            discard.setObjectName(f"packlab.recovery.discard.{item.item_id}")
            accept.clicked.connect(partial(self._resolve, window.accept_recovery, item.item_id))
            discard.clicked.connect(partial(self._resolve, window.discard_recovery, item.item_id))
            grid.addWidget(accept, row, 1)
            grid.addWidget(discard, row, 2)
            self.buttons[item.item_id] = (accept, discard)

    def _resolve(self, action: Callable[[str], object], item_id: str) -> None:
        action(item_id)
        for button in self.buttons[item_id]:
            button.setEnabled(False)
        if not any(button.isEnabled() for pair in self.buttons.values() for button in pair):
            self.accept()


def _station_runs_root(
    diagnostics_root: str | Path | None, default_project_root: str | Path | None
) -> Path | None:
    """Station runs beside the diagnostics folder (tests) or in the app's data folder
    (``<data>/projects/default`` -> ``<data>/station-runs``), never the working folder."""
    if diagnostics_root is not None:
        return Path(diagnostics_root).parent / "station-runs"
    if default_project_root is not None:
        return Path(default_project_root).parent.parent / "station-runs"
    return None


class StudioMainWindow(QMainWindow):
    """The single top-level PackLab Studio window."""

    WINDOW_OBJECT_NAME = "packlab.studio.main-window"

    def __init__(
        self,
        *,
        ingest_controller: object = None,
        receiver: object = None,
        receiver_session_factory: Callable[[], ReceiverSession] | None = None,
        preferences: PreferencesStore | None = None,
        diagnostics_root: str | Path | None = None,
        available_work_area: tuple[int, int, int, int] | None = None,
        scan_master_request_provider: Callable[[str, str], ScanMasterPromotionRequest | None]
        | None = None,
        design_model_export_source_provider: Callable[[], DesignModelExportSource | None]
        | None = None,
        export_destination_provider: DestinationProvider | None = None,
        packaging_library_service: PackagingLibraryBrowserService | None = None,
        packaging_library_root: str | Path | None = None,
        packaging_library_preview_resolver: Callable[
            [LinkedProjectRevision], ProjectPreviewResolution | None
        ]
        | None = None,
        packaging_library_related_records_resolver: Callable[
            [str], tuple[LibraryRelatedRecord, ...]
        ]
        | None = None,
        default_project_root: str | Path | None = None,
        settings_path: str | Path | None = None,
        build_backend: BuildBackend | None = None,
    ) -> None:
        super().__init__()
        self.setObjectName(self.WINDOW_OBJECT_NAME)
        self.setWindowTitle("PackLab Studio")
        self.setWindowIcon(application_icon())
        set_window_taskbar_identity(int(self.winId()))  # the taskbar shows PackLab, not Python
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.preferences = preferences
        self._settings = (
            None
            if settings_path is None
            else QSettings(str(settings_path), QSettings.Format.IniFormat)
        )
        # Language is applied at construction (restart to change); default English.
        set_language("en" if self._settings is None else self._settings.value(SETTINGS_KEY, "en"))
        # Appearance applies at once; without a settings file (tests, build smoke) Qt's default.
        self.appearance = (
            "system"
            if self._settings is None
            else apply_appearance(self._settings.value(APPEARANCE_KEY, "system"))
        )
        self.navigation = NavigationController()
        self.job_manager = JobManager()
        self.project_manager = ProjectManager(job_manager=self.job_manager)
        self.packaging_library_audit_store: PackagingLibraryAuditStore | None = None
        if packaging_library_service is not None and packaging_library_root is not None:
            raise ValueError("provide a library service or root, not both")
        if packaging_library_service is None:
            configured_root = packaging_library_root
            if configured_root is None:
                app_data_root = QStandardPaths.writableLocation(
                    QStandardPaths.StandardLocation.AppLocalDataLocation
                )
                configured_root = (
                    Path(app_data_root or Path.home() / ".local/share/PackLab Studio")
                    / "packaging-library"
                )
            self.packaging_library_audit_store = PackagingLibraryAuditStore(configured_root)
            packaging_library_service = PackagingLibraryBrowserService(
                self.packaging_library_audit_store,
                configured_root,
                preview_resolver=packaging_library_preview_resolver,
                related_records_resolver=packaging_library_related_records_resolver,
            )
        else:
            self.packaging_library_audit_store = getattr(
                packaging_library_service, "audit_store", None
            )
        self.packaging_library_service = packaging_library_service
        self.scan_master_promotion = ScanMasterPromotionAction(self.project_manager)
        self.scan_master_request_provider = scan_master_request_provider
        self.project_manager.add_listener(self._on_project_changed)
        self.autosave = AutosaveService(self.project_manager)
        self.recovery: RecoveryManager | None = None
        self.recovery_items: tuple[RecoveryItem, ...] = ()
        self.recovery_dialog: RecoveryDialog | None = None
        self.portability_dialog: QMessageBox | None = None
        self.error_dialog: QMessageBox | None = None
        self._restored_geometry = DEFAULT_GEOMETRY
        self._recovery_project: str | None = None
        self.autosave_timer = QTimer(self)
        self.autosave_timer.setSingleShot(True)
        self.autosave_timer.setInterval(AUTOSAVE_DELAY_MS)
        self.autosave_timer.timeout.connect(self.autosave_draft)
        self.save_indicator = QLabel("")
        self.save_indicator.setObjectName("packlab.status.save")
        self.statusBar().addPermanentWidget(self.save_indicator)
        default_diagnostics_root = QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.AppLocalDataLocation
        )
        self.diagnostics = DiagnosticsBundleService(
            diagnostics_root or Path(default_diagnostics_root or ".") / "diagnostics"
        )
        self._diagnostic_errors: list[dict[str, object]] = []
        self._available_work_area = available_work_area
        self.shutdown = ShutdownCoordinator(self.job_manager)
        self._shutdown_requested = False
        if receiver_session_factory is None:
            transfer_root = Path(default_diagnostics_root or Path.home() / ".packlab")
            receiver_session_factory = lambda: ReceiverSession(  # noqa: E731
                transfer_root / "transfer-inbox", tls_root=transfer_root / "transfer-tls"
            )
        self.navigation_panel = NavigationPanel()
        # One active Design Model for Labels, Exports and the library (PL-0448/0449/0460).
        self.design_workbench = DesignWorkbench()
        if design_model_export_source_provider is None:
            design_model_export_source_provider = self.design_workbench.export_source
        self._fallback_design_export = design_model_export_source_provider
        self.route_stack = RouteStack(
            design_workbench=self.design_workbench,
            ingest_controller=ingest_controller,
            receiver=receiver,
            receiver_session_factory=receiver_session_factory,
            project_manager=self.project_manager,
            packaging_library_service=packaging_library_service,
            design_model_export_source_provider=self._design_export_source,
            export_destination_provider=export_destination_provider,
            job_manager=self.job_manager,
            # beside the diagnostics folder: tests with a temp diagnostics root stay isolated
            warehouse_data_root=None if diagnostics_root is None else Path(diagnostics_root).parent,
            station_runs_root=_station_runs_root(diagnostics_root, default_project_root),
        )
        # PL-0505: the warehouse sync state stays visible on every page
        self.sync_indicator = QLabel("")
        self.sync_indicator.setObjectName("packlab.status.sync")
        self.sync_indicator.hide()
        self.statusBar().addPermanentWidget(self.sync_indicator)
        warehouse_page = self.route_stack.views.get(Route.WAREHOUSE)
        if isinstance(warehouse_page, WarehouseView):
            warehouse_page.sync_summary.connect(self._show_sync)
        self._default_project_root = (
            None if default_project_root is None else Path(default_project_root)
        )
        self.build_model = BuildModelController(
            self.job_manager, self.project_manager, backend=build_backend
        )
        self._wire_build_model()
        measure = self.route_stack.views[Route.MEASURE_DESIGN]
        if self.scan_master_request_provider is None and isinstance(measure, MeasureDesignView):
            # Editor > Promote uses the cleaned object selection from Measure & Design.
            self.scan_master_request_provider = measure.promotion_request
            measure.draft_changed.connect(self._on_draft_changed)
            measure.draft_saved.connect(self._on_draft_saved)
        editor = self.route_stack.views[Route.EDITOR]
        if isinstance(editor, ScanMasterEditorView):
            editor.promotion_requested.connect(self._promote_scan_master_from_editor)
        families = self.route_stack.views[Route.PACKAGE_FAMILIES]
        if isinstance(families, PackageFamiliesView):
            families.export_requested.connect(self._export_family_part)
            # A Design Model opened for Labels takes the Exports page back from the family.
            self.design_workbench.changed.connect(families.yield_export)
        self.navigation_panel.route_requested.connect(self.navigation.navigate)
        self.navigation_panel.parts_requested.connect(lambda: self.open_parts_screen())
        self.page_header = PageHeader()
        self.page_header.show_route(self.navigation.current_route)
        self.route_stack.show_route(self.navigation.current_route)
        self.navigation.route_changed.connect(
            lambda value: self.route_stack.show_route(Route(value))
        )
        self.navigation.route_changed.connect(
            lambda value: self.page_header.show_route(Route(value))
        )
        self.navigation.route_changed.connect(
            lambda value: self.navigation_panel.select_route(Route(value))
        )
        splitter = QSplitter(self)
        splitter.setObjectName("packlab.main.splitter")
        page = QWidget(splitter)
        page.setObjectName("packlab.page")
        page_layout = QVBoxLayout(page)
        page_layout.setContentsMargins(0, 0, 0, 0)
        page_layout.setSpacing(0)
        page_layout.addWidget(self.page_header)
        # F14: a tall page scrolls instead of pushing the Jobs dock out of the window.
        self.route_scroll = QScrollArea(page)
        self.route_scroll.setObjectName("packlab.page.scroll")
        self.route_scroll.setWidgetResizable(True)
        self.route_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.route_scroll.setWidget(self.route_stack)
        page_layout.addWidget(self.route_scroll, 1)
        splitter.addWidget(self.navigation_panel)
        splitter.addWidget(page)
        splitter.setCollapsible(0, False)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([self.navigation_panel.minimumWidth(), 10_000])
        # Normal layout, or the full-window parts screen (Scene / Objects) with its own Back.
        self.central_stack = QStackedWidget(self)
        self.central_stack.setObjectName("packlab.central")
        self.central_stack.addWidget(splitter)
        self.setCentralWidget(self.central_stack)
        self._docks_before_parts: dict[DockId, bool] | None = None
        self._parts_shown: tuple[object, tuple[Path, ...]] | None = None
        install_design_workbench(self)
        self.workspace = WorkspaceManager(self, job_manager=self.job_manager)
        self._wire_scene_panel()
        self.navigation.set_project_context(self.project_manager)
        self._sync_project_state()
        self._restore_preferences()
        self._build_menus()
        translate_widget_tree(self)  # static texts; no-op in English
        if self._default_project_root is not None:
            self.ensure_project()

    # ------------------------------------------------------------- menus (PL-0454/0455)

    MAX_RECENT_PROJECTS = 8

    def _build_menus(self) -> None:
        # Injectable choosers keep the menu actions testable offscreen.
        self.choose_new_project_path: Callable[[], str] = lambda: QFileDialog.getSaveFileName(
            self, "New project folder", str(self.dialog_folder()), "PackLab project folder (*)"
        )[0]
        self.choose_open_project_path: Callable[[], str] = lambda: QFileDialog.getExistingDirectory(
            self, "Open PackLab project", str(self.dialog_folder())
        )
        file_menu = self.menuBar().addMenu("&File")
        file_menu.setObjectName("packlab.menu.file")
        self.new_project_action = file_menu.addAction("&New Project…", self._new_project_from_menu)
        self.open_project_action = file_menu.addAction(
            "&Open Project…", self._open_project_from_menu
        )
        self.recent_menu = file_menu.addMenu("Open &Recent")
        self.recent_menu.setToolTipsVisible(True)
        self.close_project_action = file_menu.addAction(
            "&Close Project", self._close_project_from_menu
        )
        file_menu.addSeparator()
        self.portability_action = file_menu.addAction(
            "&Portability report…", self.show_portability_report
        )
        file_menu.addSeparator()
        file_menu.addAction("E&xit", self.close)
        edit_menu = self.menuBar().addMenu("&Edit")
        edit_menu.setObjectName("packlab.menu.edit")
        self.undo_action = edit_menu.addAction("&Undo selection", self.undo)
        self.undo_action.setShortcut(QKeySequence.StandardKey.Undo)
        self.redo_action = edit_menu.addAction("&Redo selection", self.redo)
        self.redo_action.setShortcut(QKeySequence.StandardKey.Redo)
        view_menu = self.menuBar().addMenu("&View")
        view_menu.setObjectName("packlab.menu.view")
        self.parts_action = view_menu.addAction("Scene / Objects", self.open_parts_screen)
        self.parts_action.setShortcut("Ctrl+Shift+O")
        self.parts_action.setEnabled(self.project_manager.layout is not None)
        view_menu.addSeparator()
        for dock_id, dock in self.workspace.docks.items():
            if dock_id is not DockId.SCENE:  # Scene / Objects is its own screen now
                view_menu.addAction(dock.toggleViewAction())
        view_menu.addSeparator()
        appearance_menu = view_menu.addMenu("&Appearance")
        appearance_menu.setObjectName("packlab.menu.appearance")
        appearance_group = QActionGroup(self)
        self.appearance_actions = {}
        for key, label in APPEARANCES.items():
            action = appearance_menu.addAction(label, partial(self.set_appearance, key))
            action.setCheckable(True)
            action.setChecked(key == self.appearance)
            appearance_group.addAction(action)
            self.appearance_actions[key] = action
        help_menu = self.menuBar().addMenu("&Help")
        help_menu.setObjectName("packlab.menu.help")
        self.diagnostic_bundle_action = help_menu.addAction(
            "Create &diagnostic bundle", self._diagnostic_bundle_from_menu
        )
        # About (version, build, licences) lives on the Settings page; Help opens it there.
        self.about_action = help_menu.addAction(
            "&About PackLab", lambda: self.navigation.navigate(Route.SETTINGS)
        )
        language_menu = help_menu.addMenu("&Language")
        language_menu.setObjectName("packlab.menu.language")
        group = QActionGroup(self)
        self.language_actions = {}
        settings_view = self.route_stack.views[Route.SETTINGS]
        assert isinstance(settings_view, SettingsView)
        for code, name in LANGUAGES.items():
            action = language_menu.addAction(name, partial(self.set_ui_language, code))
            action.setCheckable(True)
            action.setChecked(settings_view.language.currentData() == code)
            group.addAction(action)
            self.language_actions[code] = action
        settings_view.language.activated.connect(
            lambda index: self.set_ui_language(str(settings_view.language.itemData(index)))
        )
        settings_view.appearance.setCurrentIndex(settings_view.appearance.findData(self.appearance))
        settings_view.appearance.activated.connect(
            lambda index: self.set_appearance(str(settings_view.appearance.itemData(index)))
        )
        self.project_manager.add_listener(lambda _metadata: self._refresh_project_menu())
        self._refresh_project_menu()

    def set_ui_language(self, code: str) -> None:
        """Persist the UI language; it is applied on the next start (PL-0464)."""
        if code not in LANGUAGES:
            return
        if self._settings is not None:
            self._settings.setValue(SETTINGS_KEY, code)
        settings_view = self.route_stack.views[Route.SETTINGS]
        if isinstance(settings_view, SettingsView):
            settings_view.language.setCurrentIndex(settings_view.language.findData(code))
            # Shown in both languages: the current UI may not be the chosen one.
            settings_view.language_note.setText(
                "Language changes apply after restarting PackLab Studio.\n"
                "Dil değişikliği PackLab Studio yeniden başlatıldığında uygulanır."
            )
        self.language_actions[code].setChecked(True)
        self._menu_status(tr("Language changes apply after restarting PackLab Studio."))

    def set_appearance(self, key: str) -> None:
        """Save and apply Light / Dark / Follow Windows at once (PL-0538)."""
        self.appearance = apply_appearance(normalize_appearance(key))
        if self._settings is not None:
            self._settings.setValue(APPEARANCE_KEY, self.appearance)
        settings_view = self.route_stack.views[Route.SETTINGS]
        if isinstance(settings_view, SettingsView):
            settings_view.appearance.setCurrentIndex(
                settings_view.appearance.findData(self.appearance)
            )
        self.appearance_actions[self.appearance].setChecked(True)

    def recent_projects(self) -> list[str]:
        if self._settings is None:
            return []
        value = self._settings.value("projects/recent", [])
        items: list[object] = (
            [value] if isinstance(value, str) else list(value) if isinstance(value, list) else []
        )
        return [str(item) for item in items if item][: self.MAX_RECENT_PROJECTS]

    def _refresh_project_menu(self) -> None:
        layout = self.project_manager.layout
        if layout is not None and self._settings is not None:
            root = str(layout.root)
            recent = [root, *[item for item in self.recent_projects() if item != root]]
            self._settings.setValue("projects/recent", recent[: self.MAX_RECENT_PROJECTS])
        self.close_project_action.setEnabled(layout is not None)
        self.portability_action.setEnabled(layout is not None)
        self.undo_action.setEnabled(self.project_manager.can_undo())
        self.redo_action.setEnabled(self.project_manager.can_redo())
        self.recent_menu.clear()
        for item in self.recent_projects():
            action = self.recent_menu.addAction(project_display_name(item))
            action.setToolTip(item)
            action.setStatusTip(item)
            action.triggered.connect(partial(self._open_project_path, item))
        self.recent_menu.setEnabled(not self.recent_menu.isEmpty())
        name = None if self.project_manager.current is None else self.project_manager.current.name
        # "[*]" shows "*" while the Design Model has unsaved (autosaved-only) edits.
        self.setWindowTitle(f"PackLab Studio — {name}[*]" if name else "PackLab Studio[*]")

    def _menu_status(self, text: str) -> None:
        self.statusBar().showMessage(text, 15000)

    def dialog_folder(self) -> Path:
        """Start folder for project dialogs: beside the open project, the last used folder,
        else Documents/PackLab; never the bare user home with its dot-folders (F15)."""

        layout = self.project_manager.layout
        if layout is not None:
            return layout.root.parent
        if self._settings is not None:
            last = str(self._settings.value("dialogs/last_folder", "") or "")
            if last and Path(last).is_dir():
                return Path(last)
        return documents_folder()

    def _remember_folder(self, chosen: str) -> None:
        if self._settings is not None:
            self._settings.setValue("dialogs/last_folder", str(Path(chosen).parent))

    def show_error(self, title: str, reason: str, next_step: str) -> QMessageBox:
        """A visible, non-blocking error with the reason and what to do next (F4)."""

        box = QMessageBox(self)
        box.setObjectName("packlab.dialog.error")
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(title)
        box.setText(reason)
        box.setInformativeText(next_step)
        box.open()
        self.error_dialog = box
        return box

    def _new_project_from_menu(self) -> None:
        chosen = self.choose_new_project_path()
        if not chosen:
            return
        self._remember_folder(chosen)
        try:
            self.new_project(chosen, Path(chosen).name)
            self._menu_status(tr("Created project {path}").format(path=chosen))
        except Exception as error:
            self._menu_status(tr("New project failed: {error}").format(error=error))
            self.show_error(
                "New project failed",
                f"PackLab could not create a project in\n{chosen}\n\nReason: {error}",
                "Choose an empty folder you can write to, for example Documents\\PackLab.",
            )

    def _open_project_from_menu(self) -> None:
        chosen = self.choose_open_project_path()
        if chosen:
            self._remember_folder(chosen)
            self._open_project_path(chosen)

    def _open_project_path(self, path: str) -> None:
        try:
            self.open_project(path)
            self._menu_status(tr("Opened project {path}").format(path=path))
        except Exception as error:
            self._menu_status(tr("Open project failed: {error}").format(error=error))
            self.show_error(
                "Project could not be opened",
                f"PackLab could not open\n{path}\n\nReason: {error}",
                _OPEN_PROJECT_HELP,
            )

    def _close_project_from_menu(self) -> None:
        try:
            self.close_project()
            self._menu_status(tr("Project closed"))
        except Exception as error:  # e.g. a build is still running
            self._menu_status(tr("Close project failed: {error}").format(error=error))

    # ------------------------------------------------- history, autosave, recovery (PL-0456)

    def undo(self) -> Operation | None:
        return self._history_step(self.project_manager.undo, "Undo")

    def redo(self) -> Operation | None:
        return self._history_step(self.project_manager.redo, "Redo")

    def _history_step(self, step: Callable[[], Operation | None], label: str) -> Operation | None:
        panel = getattr(self, "scene_panel", None)
        try:
            if panel is not None:
                panel.owner_action = True  # undo/redo of a part selection is the owner's
            operation = step()
        except Exception as error:
            self._menu_status(f"{label} failed: {error}")
            operation = None
        else:
            if operation is None:
                self._menu_status(f"Nothing to {label.lower()}.")
            else:
                parameters = operation.parameters
                undone = label == "Undo"
                target = parameters.get("before" if undone else "after")
                what = _POINTER_LABELS.get(str(parameters.get("pointer")), "selection")
                self._menu_status(f"{label}: current {what} is now {target or 'none'}")
        finally:
            if panel is not None:
                panel.owner_action = False
        self._refresh_project_menu()
        return operation

    def _on_draft_changed(self) -> None:
        self.setWindowModified(True)
        self.save_indicator.setText(tr("Design Model: unsaved edits (autosave pending)"))
        self.autosave_timer.start()

    def _show_sync(self, state: str) -> None:
        text = tr("Warehouse sync: {state}").format(state=state) if state else ""
        self.sync_indicator.setText(text)
        self.sync_indicator.setAccessibleName(text)
        self.sync_indicator.setToolTip(text)  # the full text when the status bar is narrow
        self.sync_indicator.setVisible(bool(text))

    def autosave_draft(self) -> bool:
        """Write the unsaved Design Model draft to temp/ and checkpoint it for crash recovery."""

        measure = self.route_stack.views[Route.MEASURE_DESIGN]
        layout, recovery = self.project_manager.layout, self.project_manager.recovery
        draft = measure.draft() if isinstance(measure, MeasureDesignView) else None
        if draft is None or layout is None or recovery is None:
            return False
        try:
            target = layout.path("temp", AUTOSAVE_DRAFT_PATH)
            target.parent.mkdir(parents=True, exist_ok=True)
            ProjectManager._atomic_json(target, draft)
            recovery.checkpoint(
                AUTOSAVE_DRAFT_JOB, area="temp", relative_path=AUTOSAVE_DRAFT_PATH, resumable=True
            )
        except (OSError, ValueError) as error:
            self.save_indicator.setText(f"Autosave failed: {error}")
            return False
        self.save_indicator.setText(
            f"Design Model: unsaved edits autosaved {datetime.now():%H:%M:%S} "
            "(Save revision to keep them)"
        )
        return True

    def _on_draft_saved(self) -> None:
        self.autosave_timer.stop()
        self.setWindowModified(False)
        if self.project_manager.recovery is not None:
            self.project_manager.recovery.discard(AUTOSAVE_DRAFT_JOB)  # draft is superseded
        self.save_indicator.setText(tr("All changes saved"))

    def show_recovery_dialog(self) -> RecoveryDialog | None:
        if not self.recovery_items:
            return None
        self.recovery_dialog = RecoveryDialog(self)
        self.recovery_dialog.show()
        return self.recovery_dialog

    def show_portability_report(self) -> QMessageBox | None:
        try:
            report = self.project_manager.portability_report()
        except Exception as error:
            self._menu_status(f"Portability report failed: {error}")
            return None
        counts = Counter(item.classification.value for item in report.findings)
        missing = [
            item.reference_id
            for item in report.findings
            if item.classification.value in {"required-missing", "unsafe-link"}
        ]
        box = QMessageBox(self)
        box.setObjectName("packlab.dialog.portability")
        box.setWindowTitle("Portability report")
        box.setText(
            "This project is portable: everything it needs is inside the project folder."
            if report.portable
            else "This project is NOT portable: see the missing or unsafe items below."
        )
        lines = [f"{name}: {count}" for name, count in sorted(counts.items())]
        lines += [f"integrity {name}: {value}" for name, value in sorted(report.integrity.items())]
        lines += [f"raw evidence files: {report.raw_file_count}"]
        lines += [f"missing/unsafe: {item}" for item in missing[:10]]
        box.setInformativeText("\n".join(lines))
        box.setDetailedText(json.dumps(report.to_dict(), indent=1))
        box.open()
        self.portability_dialog = box
        return box

    def _diagnostic_bundle_from_menu(self) -> None:
        try:
            bundle = self.create_diagnostic_bundle()
            self._menu_status(tr("Diagnostic bundle written: {path}").format(path=bundle.path))
        except Exception as error:
            self._menu_status(tr("Diagnostic bundle failed: {error}").format(error=error))

    # ------------------------------------------------------------- build model (PL-0443/0453)

    def _wire_build_model(self) -> None:
        inbox = self.route_stack.views[Route.CAPTURE_INBOX]
        settings = self.route_stack.views[Route.SETTINGS]
        builds = self.route_stack.views[Route.RECONSTRUCTION]
        viewer = self.route_stack.views[Route.MODEL_VIEWER]
        assert isinstance(inbox, CaptureInboxView) and isinstance(settings, SettingsView)
        assert isinstance(builds, BuildModelView) and isinstance(viewer, ModelViewerView)
        if self._settings is not None:
            stored = self._settings.value("build/auto_after_import", True)
            settings.auto_build.setChecked(str(stored).lower() not in {"false", "0"})
            settings.auto_build.toggled.connect(
                lambda value: (
                    self._settings.setValue("build/auto_after_import", value)
                    if self._settings is not None
                    else None
                )
            )
            stored_limit = self._settings.value("build/max_concurrent", 2)
            try:
                settings.concurrent_builds.setValue(int(str(stored_limit)))
            except (TypeError, ValueError):
                pass  # keep the default
            settings.concurrent_builds.valueChanged.connect(
                lambda value: (
                    self._settings.setValue("build/max_concurrent", value)
                    if self._settings is not None
                    else None
                )
            )
            stored_quality = self._settings.value("build/quality", "fast")
            index = settings.build_quality.findData(str(stored_quality))
            if index >= 0:
                settings.build_quality.setCurrentIndex(index)
            settings.build_quality.currentIndexChanged.connect(
                lambda _index: (
                    self._settings.setValue("build/quality", settings.build_quality.currentData())
                    if self._settings is not None
                    else None
                )
            )
        self.build_model.set_max_concurrent(settings.concurrent_builds.value())
        self.build_model.set_quality(settings.build_quality.currentData())
        settings.build_quality.currentIndexChanged.connect(
            lambda _index: self.build_model.set_quality(settings.build_quality.currentData())
        )
        settings.concurrent_builds.valueChanged.connect(self.build_model.set_max_concurrent)
        inbox.build_requested.connect(self.start_build)
        # PL-0531: a finished Capture Station run goes to Capture Inbox like an imported file
        station = self.route_stack.views.get(Route.CAPTURE_STATION)
        if isinstance(station, CaptureStationView):

            def receive_station_run(path: str) -> None:
                self.navigation.navigate(Route.CAPTURE_INBOX)
                inbox.import_path(Path(path))

            station.package_ready.connect(receive_station_run)
            # PL-0532: a station stop reachable from every page while a station is connected
            stop = QPushButton(tr("Stop station"))
            stop.setObjectName("packlab.station-stop")
            stop.setToolTip(tr("Emergency stop of the capture station (Pause key on any page)."))
            stop.setStyleSheet(
                "QPushButton { background: #c62828; color: white; font-weight: bold; }"
            )
            stop.setVisible(False)
            stop.clicked.connect(station.emergency_stop)
            self.statusBar().addPermanentWidget(stop)
            station.station_connected.connect(stop.setVisible)
            pause_key = QShortcut(QKeySequence(Qt.Key.Key_Pause), self)
            pause_key.setContext(Qt.ShortcutContext.ApplicationShortcut)
            pause_key.activated.connect(station.emergency_stop)
            self.station_stop_button = stop
        # Auto-build after an import: the page only follows when the owner is on the
        # import/build pages; a phone transfer must not pull them off Measure & Design.
        inbox.scan_imported.connect(
            lambda capture_id, digest: (
                self.start_build(
                    capture_id,
                    digest,
                    navigate=not self.parts_screen_open
                    and self.navigation.current_route
                    in (Route.CAPTURE_INBOX, Route.RECONSTRUCTION),
                )
                if settings.auto_build.isChecked()
                else None
            )
        )
        self.build_model.build_started.connect(builds.track)
        self.build_model.build_finished.connect(self._on_build_finished)
        builds.open_model_requested.connect(self._open_in_viewer)
        builds.route_requested.connect(self.navigation.navigate)
        builds.build_requested.connect(self.start_build)
        # PL-0491: Delete scan; tests replace the question with a stub.
        self.confirm_scan_delete: Callable[[str], bool] = lambda text: (
            QMessageBox.question(self, tr("Delete scan"), text) == QMessageBox.StandardButton.Yes
        )
        # PL-0530: building a station run with missing or failed shots needs a yes.
        self.confirm_partial_station: Callable[[str], bool] = lambda text: (
            QMessageBox.question(self, tr("Build a partial station run"), text)
            == QMessageBox.StandardButton.Yes
        )
        self.scan_deleter = ScanDeleter(self.project_manager, lambda: inbox.session, self)
        self.scan_deleter.finished.connect(self._scan_deleted)
        builds.delete_requested.connect(self.delete_scan)
        self.build_model.build_started.connect(lambda *_args: self.refresh_builds())
        self.build_model.build_finished.connect(lambda *_args: self.refresh_builds())
        self.navigation.route_changed.connect(
            lambda value: self.refresh_builds() if value == Route.RECONSTRUCTION.value else None
        )
        mask = self.route_stack.views[Route.MASK_CORRECTION]
        if isinstance(mask, MaskCorrectionView):
            mask.route_requested.connect(self.navigation.navigate)
            builds.station_masks_requested.connect(self.open_station_masks)
            mask.station_build_requested.connect(
                lambda capture_id, digest: self.start_build(capture_id, digest)
            )
        measure = self.route_stack.views[Route.MEASURE_DESIGN]
        if isinstance(measure, MeasureDesignView):
            # Next-step buttons hand the just-built model to Measure & Design. A model the
            # owner already has open there is kept; the newer build is offered instead.
            def to_measure(value: str) -> None:
                if value != Route.MEASURE_DESIGN.value:
                    return
                path = None if builds.result is None else builds.result.model_path
                if measure.model is None:
                    measure.use_latest_build(path)
                else:
                    measure.offer_build(path)

            builds.route_requested.connect(to_measure)

    def _wire_scene_panel(self) -> None:
        """PL-0485: Scene / Objects lists the project's parts; selection drives the pages."""
        inbox = self.route_stack.views[Route.CAPTURE_INBOX]

        def entries() -> list:
            session = inbox.session if isinstance(inbox, CaptureInboxView) else None
            return [] if session is None else session.entries()

        self.scene_panel = ScenePanel(self.project_manager, self.job_manager, entries)
        self.parts_viewer = ModelViewerView()
        self.parts_viewer.setObjectName("packlab.parts.viewer")
        self.central_stack.addWidget(self._build_parts_screen())
        self.scene_panel.part_selected.connect(self._show_part)
        # a page that opens itself (a build result, a recovered draft) closes the parts screen
        self.navigation.route_changed.connect(lambda _value: self.close_parts_screen())
        # the Scene dock is retired (its panel lives on the parts screen): no toggle anywhere
        self.workspace.docks[DockId.SCENE].toggleViewAction().setVisible(False)
        self.build_model.build_finished.connect(lambda *_args: self.scene_panel.refresh())
        measure = self.route_stack.views[Route.MEASURE_DESIGN]
        if isinstance(measure, MeasureDesignView):
            measure.part_provider = self.scene_panel.selected_cloud
        self._scene_project: str | None = None
        self.project_manager.add_listener(self._reveal_scene_panel)
        self.scene_panel.refresh()

    def _reveal_scene_panel(self, _metadata: object) -> None:
        """Another project closes the parts screen; the parts are one click away
        (navigation 'Scene / Objects' or View > Scene / Objects)."""
        layout = self.project_manager.layout
        root = None if layout is None else str(layout.root)
        if root == self._scene_project:
            return
        self._scene_project = root
        if self.parts_screen_open:
            self.close_parts_screen()

    def _build_parts_screen(self) -> QWidget:
        screen = QWidget(self)
        screen.setObjectName("packlab.parts.screen")
        self.parts_back_button = QPushButton("\u2190 Back", screen)
        self.parts_back_button.setObjectName("packlab.parts.back")
        self.parts_back_button.setMinimumHeight(34)
        self.parts_back_button.clicked.connect(self.close_parts_screen)
        title = QLabel("Scene / Objects", screen)
        title.setObjectName("packlab.parts.title")
        font = title.font()
        font.setPointSizeF(font.pointSizeF() * 1.5)
        font.setBold(True)
        title.setFont(font)
        hint = QLabel(
            "Choose a part on the left: it is shown on the right. Combine, place and merge "
            "work here; Back returns to the pages.",
            screen,
        )
        hint.setObjectName("packlab.parts.hint")
        hint.setWordWrap(True)
        top = QHBoxLayout()
        top.addWidget(self.parts_back_button)
        top.addSpacing(12)
        top.addWidget(title)
        top.addStretch(1)
        body = QSplitter(screen)
        body.setObjectName("packlab.parts.splitter")
        self.scene_panel.setMinimumWidth(420)
        body.addWidget(self.scene_panel)
        body.addWidget(self.parts_viewer)
        body.setStretchFactor(0, 0)
        body.setStretchFactor(1, 1)
        body.setSizes([480, 10_000])
        layout = QVBoxLayout(screen)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)
        layout.addLayout(top)
        layout.addWidget(hint)
        layout.addWidget(body, 1)
        return screen

    def _show_in_parts_viewer(self, paths: tuple[Path, ...]) -> None:
        if paths:
            self.parts_viewer.load(*paths, background=True)
        else:
            self.parts_viewer.cancel_load()

    @property
    def parts_screen_open(self) -> bool:
        return self.central_stack.currentIndex() == 1

    def open_parts_screen(self) -> None:
        """Scene / Objects on its own: navigation, pages and docks are hidden until Back."""
        if self.parts_screen_open or self.project_manager.layout is None:
            return
        self._docks_before_parts = {
            dock_id: dock.isVisible() for dock_id, dock in self.workspace.docks.items()
        }
        for dock in self.workspace.docks.values():
            dock.hide()
        self.central_stack.setCurrentIndex(1)
        self.scene_panel.refresh()
        shown = self._parts_shown
        if shown is not None:
            self._show_in_parts_viewer(shown[1])

    def close_parts_screen(self) -> None:
        if not self.parts_screen_open:
            return
        self.central_stack.setCurrentIndex(0)
        shown = self._parts_shown
        if shown is not None:  # the pages follow the part chosen on the parts screen
            self._show_part(*shown)
        before = self._docks_before_parts or {}
        for dock_id, visible in before.items():
            if dock_id is not DockId.SCENE:
                self.workspace.docks[dock_id].setVisible(visible)
        self._docks_before_parts = None
        if before.get(DockId.JOBS):  # the owner had Jobs open: a job's end must not hide it
            self.workspace.keep_jobs_dock()
        self.workspace.update_jobs_dock()  # a job started on the parts screen stays in view

    def _show_part(self, part: object, paths: tuple[Path, ...]) -> None:
        viewer = self.route_stack.views[Route.MODEL_VIEWER]
        measure = self.route_stack.views[Route.MEASURE_DESIGN]
        if isinstance(measure, MeasureDesignView):
            label = None if part is None else tr(str(part).capitalize())
            measure.part_key = None if part is None else str(part)
            measure.show_part(label, self.scene_panel.selected_cloud() is not None)
        labels = self.route_stack.views[Route.LABELS]
        if isinstance(labels, LabelsView):
            labels.placement_provider = lambda: self.scene_panel.placement
            labels.show_part(None if part is None else str(part))
        self._parts_shown = (part, paths)
        if self.parts_screen_open:
            if self.scene_panel.owner_action and isinstance(viewer, ModelViewerView):
                viewer.pinned = False  # the owner's pick replaces a pinned model on Back
            # only the parts screen reads now (one read of a multi-million-point file, not
            # two); the Model Viewer page takes the part from the cache on Back
            self._show_in_parts_viewer(paths)
            return
        if not isinstance(viewer, ModelViewerView):
            return
        if viewer.pinned and not self.scene_panel.owner_action:
            return  # a model the owner opened stays until they pick a part again
        viewer.pinned = False
        if paths:
            viewer.load(*paths, background=True)  # 2 x 2.5M-point clouds froze the UI
        else:
            viewer.cancel_load()  # a late read of the previous part must not repaint

    def refresh_builds(self) -> None:
        """Scan list on the Build 3D Model page: inbox scans + this project's builds."""
        inbox = self.route_stack.views[Route.CAPTURE_INBOX]
        builds = self.route_stack.views[Route.RECONSTRUCTION]
        if not isinstance(inbox, CaptureInboxView) or not isinstance(builds, BuildModelView):
            return
        session = inbox.session
        try:
            entries = [] if session is None else session.entries()
        except Exception:  # unreadable inbox index: show an empty list, never crash
            entries = []
        layout = self.project_manager.layout
        try:
            roles = self.project_manager.scan_part_roles()
        except Exception:  # unreadable project state: manifest roles still show
            roles = {}
        builds.refresh_history(entries, None if layout is None else layout.root, roles)

    def resume_paired_receiver(self) -> None:
        """Pair once: a paired phone can send without the owner opening Capture Inbox.

        Called only from the real launch path (app.run), never for test/smoke windows.
        """
        inbox = self.route_stack.views[Route.CAPTURE_INBOX]
        if isinstance(inbox, CaptureInboxView):
            inbox.resume_for_paired_devices()

    def ensure_project(self):
        """Open (or create on first run) the per-user default project; no dialog needed."""
        if self.project_manager.current is not None or self._default_project_root is None:
            return self.project_manager.current
        root = self._default_project_root
        try:
            if root.exists():
                return self.project_manager.open_project(root)
            root.parent.mkdir(parents=True, exist_ok=True)
            return self.project_manager.new_project(root, "My scans")
        except Exception as error:  # surfaced in the inbox and a dialog; Studio stays usable
            self._inbox_note(f"Default project unavailable: {error}")
            self.show_error(
                "Your scans project could not be opened",
                f"PackLab could not open its default project\n{root}\n\nReason: {error}",
                _OPEN_PROJECT_HELP,
            )
            return None

    def _inbox_note(self, text: str) -> None:
        """Append to the inbox status so the import result stays visible."""
        inbox = self.route_stack.views[Route.CAPTURE_INBOX]
        if isinstance(inbox, CaptureInboxView):
            current = inbox.status_label.text()
            inbox.status_label.setText(f"{current}\n{text}" if current else text)

    def start_build(
        self, capture_id: str, package_sha256: str, *, navigate: bool = True
    ) -> str | None:
        inbox = self.route_stack.views[Route.CAPTURE_INBOX]
        assert isinstance(inbox, CaptureInboxView)
        session = inbox.session
        package = None if session is None else session.package_path(package_sha256)
        if package is None:
            self._inbox_note(f"Build model: scan {capture_id} is not in the inbox.")
            return None
        self.ensure_project()
        try:
            try:
                job_id = self.build_model.build(package, capture_id, package_sha256)
            except BuildModelError as error:
                if error.code != "station_run_incomplete" or not self.confirm_partial_station(
                    str(error)
                ):
                    raise
                job_id = self.build_model.build(
                    package, capture_id, package_sha256, accept_partial=True
                )
        except BuildModelError as error:
            self._inbox_note(f"Build model could not start: {error}")
            if error.code == "station_masks_required" and navigate:
                # PL-0530: a saved correction that cannot be used is fixed on Mask Correction
                self.open_station_masks(capture_id, package, (), package_sha256)
            return None
        except Exception as error:
            self._inbox_note(f"Build model could not start: {error}")
            return None
        if navigate:
            self.navigation.navigate(Route.RECONSTRUCTION)
        return job_id

    def open_station_masks(
        self,
        capture_id: str,
        package: Path,
        flagged: tuple[str, ...] = (),
        package_sha256: str | None = None,
    ) -> bool:
        """PL-0530: open a station scan's photo masks on the Mask Correction page."""
        mask = self.route_stack.views[Route.MASK_CORRECTION]
        layout = self.project_manager.layout
        builds = self.route_stack.views[Route.RECONSTRUCTION]
        assert isinstance(builds, BuildModelView)
        if not isinstance(mask, MaskCorrectionView) or layout is None:
            builds.status.setText(tr("Open the project before correcting station masks."))
            return False
        try:
            mask.open_station_scan(
                package,
                capture_id,
                package_sha256 or package.stem,
                layout.path("derived"),
                flagged,
            )
        except (OSError, ValueError, zipfile.BadZipFile) as error:
            builds.status.setText(
                tr("The station masks cannot be opened: {error}").format(error=error)
            )
            return False
        self.navigation.navigate(Route.MASK_CORRECTION)
        return True

    def delete_scan(self, capture_id: str, package_sha256: str) -> bool:
        """Delete a received scan after the owner confirms; True when the deletion started."""
        builds = self.route_stack.views[Route.RECONSTRUCTION]
        assert isinstance(builds, BuildModelView)
        # ponytail: any running build/Combine blocks every delete (jobs carry no scan id);
        # per-scan refusal when a job records its package digest.
        if any(job.job_type in BUSY_JOB_TYPES for job in self.job_manager.active_jobs()):
            builds.status.setText(
                tr("Delete scan: wait until the running builds and Combine steps finish.")
            )
            return False
        if self.scan_deleter.busy:
            builds.status.setText(tr("Delete scan: the last deletion is still running."))
            return False
        layout = self.project_manager.layout
        count = 0 if layout is None else len(scan_builds(layout.root, package_sha256))
        text = tr(
            "Delete scan {scan}? This removes the received scan and its report from the "
            "Capture Inbox, this project's copy, its {count} build(s) and every Combine "
            "result made from it. Scan Masters promoted from it are archived (Edit > Undo "
            "restores the archive state, not the files). Deleted files cannot be restored; "
            "other projects keep their own copy."
        ).format(scan=capture_id[:8], count=count)
        if not self.confirm_scan_delete(text):
            return False
        try:
            self.scan_deleter.start(capture_id, package_sha256)
        except Exception as error:
            builds.status.setText(tr("Delete scan failed: {error}").format(error=error))
            return False
        builds.status.setText(tr("Deleting scan {scan}…").format(scan=capture_id[:8]))
        return True

    def _scan_deleted(self, text: str, package_sha256: str) -> None:
        builds = self.route_stack.views[Route.RECONSTRUCTION]
        inbox = self.route_stack.views[Route.CAPTURE_INBOX]
        if isinstance(inbox, CaptureInboxView):
            inbox._shown_records = None  # force a redraw without the deleted scan
            if inbox._known_imports is not None:  # a re-import builds again
                inbox._known_imports.discard(package_sha256)
            inbox.refresh_inbox()
        self.refresh_builds()
        if isinstance(builds, BuildModelView):
            builds.status.setText(text)

    def _on_build_finished(self, result: BuildResult) -> None:
        builds = self.route_stack.views[Route.RECONSTRUCTION]
        if isinstance(builds, BuildModelView):
            builds.show_result(result)
        # Only an owner watching the Build page is taken to the result; elsewhere the
        # Model Viewer keeps what it shows (Open model in viewer is on the Build page).
        if (
            result.status == "succeeded"
            and result.model_path is not None
            and self.navigation.current_route is Route.RECONSTRUCTION
            and not self.parts_screen_open  # the owner stays on the parts screen
        ):
            self._open_in_viewer(result.model_path, note=result.message)

    def _open_in_viewer(self, path: Path, note: str = "") -> None:
        viewer = self.route_stack.views[Route.MODEL_VIEWER]
        if isinstance(viewer, ModelViewerView) and viewer.load(Path(path)):
            viewer.pinned = True  # later Scene refreshes do not replace it
            if note:
                viewer.status.setText(f"{note} {viewer.status.text()}")
            self.navigation.navigate(Route.MODEL_VIEWER)

    def _restore_preferences(self) -> None:
        if self.preferences is None:
            self.navigation_panel.select_route(Route.LIBRARY)
            return
        saved = self.preferences.load()
        area = self._available_work_area or self._current_work_area(saved.geometry)
        if area is not None:
            ax, ay, aw, ah = area
            area = (
                ax + _FRAME_EDGE,
                ay + _FRAME_TOP,
                aw - 2 * _FRAME_EDGE,
                ah - _FRAME_TOP - _FRAME_EDGE,
            )
        self._restored_geometry = sanitize_geometry(saved.geometry, bounds=area)
        self.setGeometry(*self._restored_geometry)
        if saved.maximized:
            self.showMaximized()
        if saved.fullscreen:
            self.showFullScreen()
        if saved.dock_state:
            self.restoreState(QByteArray.fromBase64(saved.dock_state.encode("ascii")))
            self.workspace.docks[DockId.SCENE].hide()  # an old layout had it visible
            if not self.job_manager.active_jobs():  # nor an empty idle Jobs band
                self.workspace.docks[DockId.JOBS].hide()
            self._redock_offscreen_docks()
            QTimer.singleShot(0, self._redock_offscreen_docks)  # geometry settles on show
        try:
            self.navigation.navigate(Route(saved.last_route))
        except ValueError:
            self.navigation.navigate(Route.LIBRARY)
        self.navigation_panel.select_route(self.navigation.current_route)

    def _redock_offscreen_docks(self) -> None:
        """A saved floating dock that is not fully on a screen is docked again (PL-0464)."""
        screens = [screen.availableGeometry() for screen in QGuiApplication.screens()]
        for dock in self.workspace.docks.values():
            if dock.isFloating() and not any(
                area.contains(dock.frameGeometry()) for area in screens
            ):
                dock.setFloating(False)

    def _current_work_area(
        self, geometry: tuple[int, int, int, int]
    ) -> tuple[int, int, int, int] | None:
        """Available area of the screen holding the saved window centre, else the primary one.

        One screen, not the union bounding box: in mixed multi-monitor layouts the union
        contains regions no screen shows, which put title bars off-screen (F5)."""

        x, y, width, height = geometry
        screen = QGuiApplication.screenAt(QPoint(x + width // 2, y + height // 2))
        screen = screen or QGuiApplication.primaryScreen()
        if screen is None:
            return None
        rect = screen.availableGeometry()
        return rect.x(), rect.y(), rect.width(), rect.height()

    def _design_export_source(self) -> DesignModelExportSource | None:
        """Exports page Design Model: the active package-family part, else the fallback."""

        families = self.route_stack.views.get(Route.PACKAGE_FAMILIES)
        if isinstance(families, PackageFamiliesView):
            source = families.export_source()
            if source is not None:
                return source
        fallback = self._fallback_design_export
        return None if fallback is None else fallback()

    def _export_family_part(self) -> None:
        export_view = self.route_stack.views[Route.EXPORTS]
        self.navigation.navigate(Route.EXPORTS)
        if isinstance(export_view, EngineeringExportView):
            index = export_view.source_selector.findData(ExportSourceKind.DESIGN_MODEL.value)
            export_view.source_selector.setCurrentIndex(index)
            export_view.refresh_source()

    def _on_project_changed(self, _metadata: object) -> None:
        self._sync_project_state()

    def _sync_project_state(self) -> None:
        available = self.project_manager.current is not None
        self.recovery = self.project_manager.recovery
        self.recovery_items = self.project_manager.recovery_items
        layout = self.project_manager.layout
        root = None if layout is None else str(layout.root)
        if root != self._recovery_project:  # project opened, switched or closed
            self._recovery_project = root
            self.autosave_timer.stop()
            self.setWindowModified(False)
            self.save_indicator.setText("")
            if self.recovery_items:
                QTimer.singleShot(0, self.show_recovery_dialog)
        self.navigation_panel.set_project_available(available)
        self.route_stack.set_project_available(available)
        self.workspace.set_project_available(available)
        if hasattr(self, "parts_action"):
            self.parts_action.setEnabled(available)

    def _promote_scan_master_from_editor(self, actor_id: str, reason: str) -> None:
        editor = self.route_stack.views[Route.EDITOR]
        if not isinstance(editor, ScanMasterEditorView):
            return
        if self.scan_master_request_provider is None:
            editor.set_promotion_status("No eligible captured cleanup selection is loaded.")
            return
        metadata = self.project_manager.current
        if metadata is None:
            editor.set_promotion_status("Open a project before promoting Scan Master.")
            return
        try:
            request = self.scan_master_request_provider(actor_id, reason)
            if request is None:
                editor.set_promotion_status("Promotion cancelled; no revision was created.")
                return
            request = replace(request, actor_id=actor_id, reason=reason)
            revision = self.scan_master_promotion.promote(
                request, expected_project_revision=metadata.revision
            )
        except Exception as error:
            editor.set_promotion_status(f"Promotion rejected: {error}")
            return
        editor.set_promotion_status(
            f"Selected Scan Master {revision.revision_id}; "
            "DEFERRED_OWNER_VALIDATION; scale state inherited; mold_use_authorized=false."
        )

    def new_project(self, root: str | Path, name: str):
        return self.project_manager.new_project(root, name)

    def open_project(self, root: str | Path):
        return self.project_manager.open_project(root)

    def close_project(self, *, allow_active_jobs: bool = False) -> None:
        self.project_manager.close(allow_active_jobs=allow_active_jobs)

    def accept_recovery(self, item_id: str):
        draft = None
        layout = self.project_manager.layout
        if item_id == AUTOSAVE_DRAFT_JOB and layout is not None:
            try:  # read before accepting; accept keeps the file, discard deletes it
                draft = json.loads(layout.path("temp", AUTOSAVE_DRAFT_PATH).read_text("utf-8"))
            except (OSError, ValueError):
                draft = None
        item = self.project_manager.accept_recovery(item_id)
        self._sync_project_state()
        measure = self.route_stack.views[Route.MEASURE_DESIGN]
        if (
            item is not None
            and item.status is RecoveryStatus.RESUMABLE  # digest still matches the checkpoint
            and isinstance(draft, dict)
            and isinstance(measure, MeasureDesignView)
        ):
            self.navigation.navigate(Route.MEASURE_DESIGN)
            if measure.busy:
                keep = True
                measure.status.setText(
                    tr(
                        "Recover draft: waiting for the step in progress; the draft is "
                        "restored as soon as it is done."
                    )
                )
                project = self.project_manager.layout

                def when_free() -> None:
                    if self.project_manager.layout is not project:
                        return  # another project was opened meanwhile
                    if measure.busy:
                        QTimer.singleShot(200, when_free)
                        return
                    recovery = self.project_manager.recovery
                    try:
                        offered = recovery is not None and any(
                            entry.item_id == AUTOSAVE_DRAFT_JOB
                            and entry.status is RecoveryStatus.RESUMABLE
                            for entry in recovery.inspect()
                        )
                    except (OSError, ValueError, AttributeError, TypeError) as error:
                        # unreadable recovery record: never restore blindly, and say why
                        measure.status.setText(
                            tr("Recover draft: not restored - the recovery record cannot be read: ")
                            + str(error)
                        )
                        return
                    # Discarded, or superseded by a save, or the owner designed meanwhile:
                    # the old draft must not be laid over newer work.
                    if offered and measure.design is None:
                        measure.restore_draft(draft)
                    else:
                        measure.status.setText(
                            tr(
                                "Recover draft: not restored - it was discarded or saved, "
                                "or a newer design was made meanwhile."
                            )
                        )

                QTimer.singleShot(200, when_free)
            else:
                keep = measure.restore_draft(draft)  # True: restored, or the re-fit started
            recovery = self.project_manager.recovery
            if keep and recovery is not None:
                # Accepting only kept the file. Keep it checkpointed until the restored design
                # is saved (saving discards it; editing re-autosaves it), so a re-fit that
                # fails, or a crash during it, does not lose the draft. A clean close clears
                # checkpoints, as for any unsaved autosaved edit.
                try:
                    recovery.checkpoint(
                        AUTOSAVE_DRAFT_JOB,
                        area="temp",
                        relative_path=AUTOSAVE_DRAFT_PATH,
                        resumable=True,
                    )
                except (OSError, ValueError) as error:
                    self.save_indicator.setText(f"Recovery checkpoint failed: {error}")
                # (recovery_items above were read before this checkpoint; nothing in this
                # session reads them again before the project is reopened)
        return item

    def discard_recovery(self, item_id: str):
        item = self.project_manager.discard_recovery(item_id)
        self._sync_project_state()
        return item

    def create_diagnostic_bundle(
        self, destination: str | Path | None = None, *, logs: str = ""
    ) -> DiagnosticBundle:
        errors = list(self._diagnostic_errors)
        errors.extend(
            {"job_id": job.job_id, "error": job.error, "message": job.message}
            for job in self.job_manager.jobs()
            if job.error
        )
        return self.diagnostics.create_bundle(
            destination,
            logs=logs,
            build_info=asdict(current_build_info()),
            project_summary=self.project_manager.project_summary(),
            active_jobs=[
                {
                    "job_id": job.job_id,
                    "state": job.state.value,
                    "progress": job.progress,
                    "message": job.message,
                }
                for job in self.job_manager.active_jobs()
            ],
            structured_errors=errors,
        )

    def closeEvent(self, event: QCloseEvent) -> None:
        if not self._shutdown_requested and self.job_manager.active_jobs():
            event.ignore()
            self._shutdown_requested = True
            self.shutdown.begin(lambda result: self._finish_shutdown(result))
            return
        capture_inbox = self.route_stack.views[Route.CAPTURE_INBOX]
        if isinstance(capture_inbox, CaptureInboxView):
            capture_inbox.shutdown()
        station = self.route_stack.views.get(Route.CAPTURE_STATION)
        if isinstance(station, CaptureStationView):
            station.shutdown()  # never leave a unit moving
        warehouse = self.route_stack.views.get(Route.WAREHOUSE)
        if isinstance(warehouse, WarehouseView):
            warehouse.mark_closed()  # stops in the background; a late sign-in is ignored
        self.autosave.shutdown_flush()
        self.project_manager.close(allow_active_jobs=self._shutdown_requested)
        if self.preferences is not None:
            # closed on the parts screen: save the pages' docks, not the all-hidden screen
            for dock_id, visible in (self._docks_before_parts or {}).items():
                if dock_id is not DockId.SCENE:
                    self.workspace.docks[dock_id].setVisible(visible)
            state = self.saveState().toBase64().toStdString()
            # Normal (un-maximized) client geometry: x()/y() are the frame origin and drifted
            # the window up by a title bar each restart; the maximized size is no restore size.
            normal = (
                self.normalGeometry()
                if self.isMaximized() or self.isFullScreen()
                else self.geometry()
            )
            geometry = (
                (normal.x(), normal.y(), normal.width(), normal.height())
                if normal.isValid()  # invalid when maximized before the first show
                else self._restored_geometry
            )
            self.preferences.save(
                WindowPreferences(
                    geometry=geometry,
                    maximized=self.isMaximized(),
                    fullscreen=self.isFullScreen(),
                    dock_state=state,
                    last_route=self.navigation.current_route.value,
                )
            )
        super().closeEvent(event)

    def _finish_shutdown(self, _result: object) -> None:
        self.close()
