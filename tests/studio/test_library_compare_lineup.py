from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from tests.core.test_packaging_asset import _asset

from packlab_core.packaging_sku_library import PackagingSkuStatus
from packlab_studio.app import create_application
from packlab_studio.packaging_library_audit import PackagingLibraryAuditStore
from packlab_studio.packaging_library_browser import (
    PackagingLibraryBrowserService,
    PackagingLibraryBrowserView,
)
from packlab_studio.shelf_lineup import ShelfLineupWidget
from packlab_studio.supplier_comparison import SupplierComparisonWidget

NOW = datetime(2026, 11, 30, 12, tzinfo=UTC)


def _view(tmp_path: Path) -> tuple[PackagingLibraryBrowserView, PackagingLibraryBrowserService]:
    store = PackagingLibraryAuditStore(tmp_path / "library", clock=lambda: NOW)
    for asset in (
        _asset(asset_id="bottle-a", display_name="Bottle A", supplier_id="supplier-a"),
        _asset(asset_id="bottle-b", display_name="Bottle B", supplier_id="supplier-b"),
    ):
        store.create_asset(
            asset,
            expected_state_revision=store.snapshot().state_revision,
            actor_id="operator-1",
            reason="test asset",
        )
    service = PackagingLibraryBrowserService(store, tmp_path / "library")
    return PackagingLibraryBrowserView(service), service


def _select_all(view: PackagingLibraryBrowserView) -> None:
    for row in range(view.item_view.count()):
        view.item_view.item(row).setSelected(True)


def test_compare_needs_two_assets_then_opens_the_comparison(tmp_path: Path) -> None:
    create_application(["packlab-library-compare-test"])
    view, service = _view(tmp_path)
    view.item_view.setCurrentRow(0)
    view.compare_button.click()
    assert "two or more assets" in view.selection_summary.text()

    _select_all(view)
    assert len(view.selected_summaries()) == 2
    assets = service.packaging_assets(view.selected_summaries())
    assert [a.revision_id for a in assets] == [s.revision_id for s in view.selected_summaries()]
    view.compare_button.click()
    dialog = view.last_dialog
    assert dialog.findChild(SupplierComparisonWidget) is not None
    dialog.close()


def test_shelf_lineup_needs_skus_and_then_draws_them(tmp_path: Path) -> None:
    create_application(["packlab-library-lineup-test"])
    view, service = _view(tmp_path)
    _select_all(view)
    view.lineup_button.click()
    assert "library_asset_has_no_sku: Bottle" in view.selection_summary.text()

    for summary in service.list_assets():
        service.create_sku_from_asset(
            summary,
            sku_id=f"sku-{summary.asset_id}",
            display_name=f"SKU {summary.display_name}",
            status=PackagingSkuStatus.ACTIVE,
            artwork_references=(),
            expected_state_revision=service.audit_store.snapshot().state_revision,
            actor_id="operator-1",
            reason="test sku",
        )
    view.refresh()
    _select_all(view)
    view.lineup_button.click()
    dialog = view.last_dialog
    widget = dialog.findChild(ShelfLineupWidget)
    assert widget is not None
    dialog.close()
