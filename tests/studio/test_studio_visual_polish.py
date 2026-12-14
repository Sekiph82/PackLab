"""PL-0464: readable navigation, sane default docks, page headers, title and language."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from packlab_studio.app import create_application
from packlab_studio.capture_inbox import QR_SIZE_PX, qr_pixmap
from packlab_studio.i18n import SETTINGS_KEY, language
from packlab_studio.navigation import ROUTE_TEXT, Route
from packlab_studio.preferences import PreferencesStore
from packlab_studio.shell import StudioMainWindow
from packlab_studio.workspace import DockId

# Logical sizes: owner screens at 100 % and 1920x1080 at 150 % (1280x720 logical).
SIZES = ((1389, 868), (1920, 1080), (1280, 720))


def _labels_fit(window: StudioMainWindow) -> list[str]:
    """Labels whose icon+text do not fit the visible navigation viewport."""
    nav = window.navigation_panel.list
    viewport = nav.viewport().width()
    metrics = nav.fontMetrics()
    icon = nav.iconSize().width()
    bad = []
    for row in range(nav.count()):
        item = nav.item(row)
        needed = metrics.horizontalAdvance(item.text()) + icon + 8
        if needed > viewport or nav.visualItemRect(item).width() < needed:
            bad.append(item.text())
    return bad


def _window(monkeypatch, tmp_path, **kwargs) -> tuple[QApplication, StudioMainWindow]:
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = create_application(["packlab-visual-polish-test"])
    window = StudioMainWindow(
        diagnostics_root=tmp_path / "diagnostics",
        packaging_library_root=tmp_path / "library",
        **kwargs,
    )
    return app, window


def test_navigation_labels_are_never_elided(monkeypatch, tmp_path) -> None:
    for code in ("en", "tr"):
        settings = tmp_path / f"{code}.ini"
        QSettings(str(settings), QSettings.Format.IniFormat).setValue(SETTINGS_KEY, code)
        app, window = _window(monkeypatch, tmp_path, settings_path=settings)
        try:
            window.show()
            for width, height in SIZES:
                window.resize(width, height)
                app.processEvents()
                assert _labels_fit(window) == [], (code, width, height)
                assert not window.navigation_panel.list.horizontalScrollBar().isVisible()
        finally:
            window.close()
            app.processEvents()


def test_navigation_fits_at_150_percent_scaling(tmp_path) -> None:
    script = textwrap.dedent(
        """
        from packlab_studio.app import create_application
        from packlab_studio.shell import StudioMainWindow
        app = create_application(["scaled"])
        window = StudioMainWindow()
        window.show()
        nav = window.navigation_panel.list
        for size in ((1389, 868), (1920, 1080)):
            window.resize(*size)
            app.processEvents()
            for row in range(nav.count()):
                item = nav.item(row)
                need = nav.fontMetrics().horizontalAdvance(item.text()) + nav.iconSize().width()
                assert need + 8 <= nav.viewport().width(), (size, item.text())
        assert app.devicePixelRatio() == 1.5, app.devicePixelRatio()
        window.close()
        print("ok")
        """
    )
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_SCALE_FACTOR="1.5")
    result = subprocess.run(
        [sys.executable, "-c", script], capture_output=True, text=True, env=env, timeout=120
    )
    assert result.returncode == 0 and "ok" in result.stdout, result.stderr[-2000:]


def test_empty_docks_hidden_and_jobs_dock_compact_until_a_job_runs(monkeypatch, tmp_path) -> None:
    app, window = _window(monkeypatch, tmp_path)
    try:
        window.show()
        app.processEvents()
        docks = window.workspace.docks
        assert set(docks) == {DockId.SCENE, DockId.JOBS}  # no empty placeholder panels
        assert docks[DockId.SCENE].isHidden()
        view_menu = next(
            m
            for m in window.menuBar().findChildren(type(window.recent_menu))
            if m.objectName() == "packlab.menu.view"
        )
        # Scene / Objects is its own screen, opened from View or the navigation
        assert docks[DockId.SCENE].toggleViewAction() not in view_menu.actions()
        assert window.parts_action in view_menu.actions()
        # Help > About PackLab opens the Settings page, where About (version, build) lives
        from packlab_studio.navigation import Route

        window.about_action.trigger()
        assert window.navigation.current_route is Route.SETTINGS
        jobs = docks[DockId.JOBS]
        idle_max = jobs.widget().maximumHeight()
        assert not jobs.isVisible() and idle_max < 80  # no empty band while idle
        job = window.job_manager.create("Build model", "build", job_id="job-1")
        window.job_manager.start(job.job_id)
        app.processEvents()
        assert jobs.isVisible() and jobs.widget().maximumHeight() > idle_max
        assert "1" in jobs.windowTitle()
        window.job_manager.succeed(job.job_id)
        assert jobs.widget().maximumHeight() == idle_max
        assert not jobs.isVisible()  # the band it showed for the job goes again
    finally:
        window.close()
        app.processEvents()


def test_every_route_has_a_page_header(monkeypatch, tmp_path) -> None:
    app, window = _window(monkeypatch, tmp_path)
    try:
        window.new_project(tmp_path / "project", "Bottle 500 ml")
        window.show()
        for route in Route:
            window.navigation.navigate(route)
            app.processEvents()
            title, description, _icon = ROUTE_TEXT[route]
            assert window.page_header.title.text() == title
            assert window.page_header.description.text() == description
            assert window.page_header.isVisible()
        # One title, no " - PackLab Studio" suffix added by an application display name.
        assert window.windowTitle() == "PackLab Studio — Bottle 500 ml[*]"
        assert QApplication.applicationDisplayName() in ("", "PackLab Studio")
    finally:
        window.close()
        app.processEvents()


def test_language_setting_persists_and_turkish_applies_on_start(monkeypatch, tmp_path) -> None:
    settings = tmp_path / "settings.ini"
    app, window = _window(monkeypatch, tmp_path, settings_path=settings)
    try:
        assert language() == "en"
        assert window.navigation_panel.item_for(Route.LIBRARY).text() == "Packaging Library"
        window.language_actions["tr"].trigger()
        assert QSettings(str(settings), QSettings.Format.IniFormat).value(SETTINGS_KEY) == "tr"
    finally:
        window.close()
        app.processEvents()
    app, window = _window(monkeypatch, tmp_path, settings_path=settings)
    try:
        assert language() == "tr"
        assert window.navigation_panel.item_for(Route.LIBRARY).text() == "Ambalaj Kütüphanesi"
        assert window.page_header.title.text() == "Ambalaj Kütüphanesi"
        nav = window.navigation_panel.list
        assert "ÜRETİM" in [nav.item(row).text() for row in range(nav.count())]
        inbox = window.route_stack.views[Route.CAPTURE_INBOX]
        assert inbox.receive_button.text() == "iPhone'dan al"
        assert window.menuBar().actions()[0].text() == "&Dosya"
        settings_view = window.route_stack.views[Route.SETTINGS]
        assert settings_view.language.currentData() == "tr"
        # Audit identifiers stay verbatim next to the Turkish explanation.
        editor = window.route_stack.views[Route.EDITOR]
        assert "DEFERRED_OWNER_VALIDATION" in editor.authority_status.text()
        assert "doğrulanmadı" in editor.authority_status.text()
    finally:
        window.close()
        app.processEvents()
    app, window = _window(monkeypatch, tmp_path)  # no settings: English again
    assert language() == "en"
    window.close()
    app.processEvents()


def test_every_page_fits_1280x720_without_horizontal_overflow(monkeypatch, tmp_path) -> None:
    for code in ("en", "tr"):
        settings = tmp_path / f"fit-{code}.ini"
        QSettings(str(settings), QSettings.Format.IniFormat).setValue(SETTINGS_KEY, code)
        app, window = _window(monkeypatch, tmp_path, settings_path=settings)
        try:
            window.resize(1280, 720)
            window.show()
            app.processEvents()
            assert window.minimumSizeHint().width() <= 1280
            for route in Route:
                window.navigation.navigate(route)
                app.processEvents()
                assert window.width() <= 1280, (code, route)
                assert not window.route_scroll.horizontalScrollBar().isVisible(), (code, route)
                assert not window.workspace.docks[DockId.JOBS].isVisible(), (code, route)
        finally:
            window.close()
            app.processEvents()


def test_floating_dock_off_screen_is_docked_again(monkeypatch, tmp_path) -> None:
    app, window = _window(monkeypatch, tmp_path)
    try:
        window.show()
        scene = window.workspace.docks[DockId.SCENE]
        scene.show()
        scene.setFloating(True)
        scene.move(-5000, -5000)
        app.processEvents()
        window._redock_offscreen_docks()  # runs after restoring a saved dock state
        assert not scene.isFloating()
    finally:
        window.close()
        app.processEvents()


def test_old_saved_dock_state_is_dropped(tmp_path) -> None:
    path = tmp_path / "window-preferences.json"
    path.write_text(json.dumps({"schema_version": 1, "dock_state": "AAAA"}), encoding="utf-8")
    loaded = PreferencesStore(path).load()
    assert loaded.dock_state == "" and loaded.schema_version == 2


def test_qr_code_is_bounded_and_inbox_scrolls(monkeypatch, tmp_path) -> None:
    app, window = _window(monkeypatch, tmp_path)
    try:
        pixmap = qr_pixmap('{"payload": "x"}')
        logical = pixmap.width() / pixmap.devicePixelRatio()
        assert QR_SIZE_PX * 0.6 <= logical <= 300
        inbox = window.route_stack.views[Route.CAPTURE_INBOX]
        assert inbox.scroll_area.widgetResizable()
    finally:
        window.close()
        app.processEvents()


def test_page_level_fixes_f7_to_f16(monkeypatch, tmp_path) -> None:
    from packlab_studio.build_model import BuildModelView
    from packlab_studio.engineering_export import EngineeringExportView
    from packlab_studio.mask_correction import MaskCorrectionView
    from packlab_studio.model_viewer import ModelViewerView
    from packlab_studio.package_families_view import PackageFamiliesView
    from packlab_studio.receiver_session import InboxEntry
    from packlab_studio.viewport import PointCloudGeometry, SceneObjectKind

    app, window = _window(monkeypatch, tmp_path)
    try:
        window.new_project(tmp_path / "project", "Jar")
        window.show()
        views = window.route_stack.views
        # F14: pages scroll inside the window, so docks keep their space.
        assert window.route_scroll.widget() is window.route_stack
        # F8: Fit centres on the robust (outlier-free) box of the model.
        viewer = views[Route.MODEL_VIEWER]
        assert isinstance(viewer, ModelViewerView)
        cloud = [(10.0 + x * 0.01, 5.0, 2.0 + x * 0.01) for x in range(100)]
        cloud += [(1000.0, 1000.0, 1000.0)]  # a far SfM outlier
        viewer.service.add_geometry(
            "model", SceneObjectKind.SCAN_MESH, PointCloudGeometry(tuple(cloud))
        )
        viewer.fit()
        camera = viewer.service.state.camera
        assert abs(camera.target[0] - 10.5) < 0.1 and camera.distance < 5
        # F9: Mask Correction explains itself and leads somewhere.
        mask = views[Route.MASK_CORRECTION]
        assert isinstance(mask, MaskCorrectionView)
        window.navigation.navigate(Route.MASK_CORRECTION)
        assert mask.idle_help.isVisible()
        mask.measure_button.click()
        assert window.navigation.current_route is Route.MEASURE_DESIGN
        # F10: Exports empty state, no purposeless Cancel.
        exports = views[Route.EXPORTS]
        assert isinstance(exports, EngineeringExportView)
        window.navigation.navigate(Route.EXPORTS)
        assert exports.empty_state.isVisible() and not exports.cancel_button.isVisible()
        # F12: impossible Library actions are disabled with a reason.
        library = views[Route.LIBRARY]
        window.navigation.navigate(Route.LIBRARY)
        app.processEvents()
        assert not library.create_sku_button.isEnabled()
        assert library.create_sku_button.toolTip()
        # F7: a family change clears the stale status line.
        families = views[Route.PACKAGE_FAMILIES]
        assert isinstance(families, PackageFamiliesView)
        families.status.setText("Closure: stale")
        families.family.setCurrentIndex(
            (families.family.currentIndex() + 1) % families.family.count()
        )
        assert "stale" not in families.status.text()
        # F16: scans with their latest build state and Build/Open actions.
        builds = views[Route.RECONSTRUCTION]
        assert isinstance(builds, BuildModelView)
        digest = "a" * 64
        workspace = tmp_path / "project" / "working" / "reconstruction" / "r-1"
        (workspace / "outputs" / "mvs").mkdir(parents=True)
        (workspace / "outputs" / "mvs" / "scene_dense.ply").write_bytes(b"ply\n")
        (workspace / "manifest.json").write_text(
            json.dumps({"source_digest": digest, "state": "succeeded"}), encoding="utf-8"
        )
        entry = InboxEntry("cap-1", digest, "imported", "network", 12, "", "iPhone 16", 0.0)
        requested: list[tuple[str, str]] = []
        builds.build_requested.connect(lambda *args: requested.append(args))
        builds.refresh_history([entry], tmp_path / "project")
        builds.history.setCurrentRow(0)
        assert "built" in builds.history.item(0).text()
        assert builds.open_selected_button.isEnabled()
        builds.build_selected_button.click()
        assert requested == [("cap-1", digest)]
    finally:
        window.close()
        app.processEvents()


def test_navigation_is_grouped_in_work_order(monkeypatch, tmp_path) -> None:
    from PySide6.QtCore import Qt

    from packlab_studio.navigation import NAVIGATION_GROUPS

    app, window = _window(monkeypatch, tmp_path)
    try:
        nav = window.navigation_panel.list
        rows = [nav.item(row) for row in range(nav.count())]
        headings = [item.text() for item in rows if item.data(0x0100) is None]
        assert headings == ["SCAN", "DESIGN", "PRODUCTION", "WAREHOUSE", "APP"]
        for item in rows:
            if item.data(0x0100) is None:
                assert item.flags() == Qt.ItemFlag.NoItemFlags  # a label, never a page
        routes = [Route(item.data(0x0100)) for item in rows if item.data(0x0100) is not None]
        assert sorted(routes) == sorted(Route)  # every page once
        assert routes == [route for _group, group in NAVIGATION_GROUPS for route in group]
    finally:
        window.close()
        app.processEvents()


def test_running_jobs_show_in_the_status_bar(monkeypatch, tmp_path) -> None:
    app, window = _window(monkeypatch, tmp_path)
    try:
        window.show()
        status = window.workspace.jobs_status
        assert not status.isVisible()
        job = window.job_manager.create("Build model", "build", job_id="job-1")
        window.job_manager.start(job.job_id)
        app.processEvents()
        assert status.isVisible() and status.text() == "1 job running"
        jobs = window.workspace.docks[DockId.JOBS]
        status.click()  # hides the panel the job showed
        assert not jobs.isVisible()
        window.job_manager.succeed(job.job_id)
        app.processEvents()
        assert not status.isVisible()
    finally:
        window.close()
        app.processEvents()


def test_an_item_selected_by_assistive_technology_opens_its_page(monkeypatch, tmp_path) -> None:
    """Screen readers / UI Automation select an item without making it current."""
    app, window = _window(monkeypatch, tmp_path)
    try:
        window.show()
        item = window.navigation_panel.item_for(Route.SETTINGS)
        window.navigation_panel.list.clearSelection()
        item.setSelected(True)  # what a SelectionItemPattern.Select() does
        app.processEvents()
        assert window.navigation.current_route is Route.SETTINGS
    finally:
        window.close()
        app.processEvents()
