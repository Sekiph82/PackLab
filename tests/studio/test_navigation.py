from __future__ import annotations

import pytest

from packlab_studio.mask_correction import MaskCorrectionView
from packlab_studio.navigation import NavigationController, NavigationError, Route
from packlab_studio.shell import StudioMainWindow


def test_all_routes_transition_and_state_is_deterministic() -> None:
    controller = NavigationController()
    for route in Route:
        assert controller.navigate(route.value) is route
        assert controller.current_route is route


def test_unknown_route_fails_without_changing_current_route() -> None:
    controller = NavigationController()
    with pytest.raises(NavigationError):
        controller.navigate("not-a-route")
    assert controller.current_route is Route.LIBRARY


def test_window_composes_capture_inbox_with_m05_services(monkeypatch) -> None:
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from packlab_studio.app import create_application

    app = create_application(["packlab-navigation-test"])
    ingest = object()
    receiver = object()
    window = StudioMainWindow(ingest_controller=ingest, receiver=receiver)
    capture = window.route_stack.views[Route.CAPTURE_INBOX]
    assert capture.ingest_controller is ingest
    assert capture.receiver is receiver
    window.navigation.navigate(Route.SETTINGS)
    assert window.navigation.current_route is Route.SETTINGS
    window.close()
    app.processEvents()


def test_manual_mask_correction_route_is_project_gated_and_composed_offscreen(monkeypatch) -> None:
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from packlab_studio.app import create_application

    app = create_application(["packlab-mask-correction-navigation-test"])
    window = StudioMainWindow()
    view = window.route_stack.views[Route.MASK_CORRECTION]
    assert isinstance(view, MaskCorrectionView)
    assert not view.isEnabled()
    window.navigation_panel.set_project_available(True)
    window.route_stack.set_project_available(True)
    assert view.isEnabled()
    window.navigation.navigate(Route.MASK_CORRECTION)
    assert window.route_stack.currentWidget() is view
    window.close()
    app.processEvents()


def test_warehouse_sync_state_shows_in_the_status_bar(monkeypatch, tmp_path) -> None:
    """PL-0505: the sync state of the Warehouse page is visible from every page."""
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from packlab_core.sync_loop import SyncStatus
    from packlab_studio.app import create_application
    from packlab_studio.warehouse_view import WarehouseView

    class Loop:
        def stop(self, timeout_s: float = 10.0) -> bool:
            return True

    app = create_application(["packlab-sync-status-test"])
    window = StudioMainWindow(diagnostics_root=tmp_path / "diagnostics")  # isolated sign-in
    warehouse = window.route_stack.views[Route.WAREHOUSE]
    assert isinstance(warehouse, WarehouseView)
    assert warehouse.data_root == tmp_path
    assert window.sync_indicator.isHidden()  # nothing to say before a sign-in
    loop = Loop()
    warehouse.loop = loop  # type: ignore[assignment]
    warehouse._show_status((loop, SyncStatus(online=False, waiting=2)))
    text = window.sync_indicator.text()
    assert not window.sync_indicator.isHidden()
    assert text.startswith("Warehouse sync: Offline") and "2 waiting." in text
    assert window.sync_indicator.accessibleName() == text == window.sync_indicator.toolTip()
    warehouse._show_status((loop, SyncStatus(last_error="invalid_token")))  # sign-in expired
    assert window.sync_indicator.text().endswith("sign in again.")
    warehouse.loop = None
    warehouse._end_session()  # what sign-out and a new sign-in go through
    assert window.sync_indicator.isHidden()
    window.close()
    app.processEvents()
