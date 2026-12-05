from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from PySide6.QtCore import QItemSelectionModel
from tests.core.test_packaging_asset import _asset

from packlab_core.packaging_sku_library import PackagingSkuStatus
from packlab_studio import i18n
from packlab_studio.app import create_application
from packlab_studio.packaging_library_audit import PackagingLibraryAuditStore
from packlab_studio.packaging_library_browser import (
    _LINEUP_REFUSALS,
    PackagingLibraryBrowserService,
    PackagingLibraryBrowserView,
)
from packlab_studio.shelf_lineup import ShelfLineupWidget
from packlab_studio.supplier_comparison import _FIELDS, SupplierComparisonWidget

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


def _sku(service: PackagingLibraryBrowserService, asset_id: str, sku_id: str, status) -> None:
    summary = next(s for s in service.list_assets() if s.asset_id == asset_id)
    service.create_sku_from_asset(
        summary,
        sku_id=sku_id,
        display_name=f"SKU {sku_id}",
        status=status,
        artwork_references=(),
        expected_state_revision=service.audit_store.snapshot().state_revision,
        actor_id="operator-1",
        reason="test sku",
    )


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
    assert view.selection_summary.text() == "2 assets selected."
    assets = service.packaging_assets(view.selected_summaries())
    assert [a.revision_id for a in assets] == [s.revision_id for s in view.selected_summaries()]
    view.compare_button.click()
    dialog = view.last_dialog
    assert dialog is not None and dialog.findChild(SupplierComparisonWidget) is not None
    dialog.close()


def test_shelf_lineup_uses_only_active_skus_of_the_exact_revisions(tmp_path: Path) -> None:
    create_application(["packlab-library-lineup-test"])
    view, service = _view(tmp_path)
    _select_all(view)
    view.lineup_button.click()
    assert "this asset revision has no active SKU (Bottle" in view.selection_summary.text()

    _sku(service, "bottle-a", "sku-a-red", PackagingSkuStatus.ACTIVE)
    _sku(service, "bottle-a", "sku-a-blue", PackagingSkuStatus.ACTIVE)
    _sku(service, "bottle-a", "sku-a-old", PackagingSkuStatus.ARCHIVED)
    _sku(service, "bottle-b", "sku-b", PackagingSkuStatus.ACTIVE)
    view.refresh()

    # one asset with two active SKUs is a valid lineup on its own
    view.item_view.setCurrentRow(0)
    pairs = service.shelf_lineup_sources(view.selected_summaries())
    assert sorted(sku.sku_id for sku, _asset in pairs) == ["sku-a-blue", "sku-a-red"]

    _select_all(view)
    pairs = service.shelf_lineup_sources(view.selected_summaries())
    assert sorted(sku.sku_id for sku, _ in pairs) == ["sku-a-blue", "sku-a-red", "sku-b"]
    assert all(sku.packaging_asset_revision_id == asset.revision_id for sku, asset in pairs)
    view.lineup_button.click()
    dialog = view.last_dialog
    assert dialog is not None
    widget = dialog.findChild(ShelfLineupWidget)
    assert widget is not None and len(widget.plan.entries) == 3
    dialog.close()


def test_ctrl_deselect_keeps_details_and_create_sku_on_a_selected_item(tmp_path: Path) -> None:
    create_application(["packlab-library-selection-test"])
    view, _service = _view(tmp_path)
    first, second = view.item_view.item(0), view.item_view.item(1)
    view.item_view.setCurrentItem(first)
    view.item_view.setCurrentItem(second, QItemSelectionModel.SelectionFlag.Select)
    assert len(view.selected_summaries()) == 2
    view.create_sku_button.click()
    assert "exactly one" in view.selection_summary.text()
    # Ctrl+click on the current item deselects it: current moves to the remaining selection
    view.item_view.setCurrentItem(second, QItemSelectionModel.SelectionFlag.Deselect)
    assert view.item_view.selectedItems() == [first]
    assert view.item_view.currentItem() is first
    assert view.selected_asset_id == first.data(256)


def test_new_texts_have_turkish() -> None:
    texts = (
        set(_LINEUP_REFUSALS.values())
        | {
            "Compare suppliers…",
            "Shelf lineup…",
            "{count} assets selected.",
            "Select exactly one packaging asset before creating a SKU.",
            "Select assets whose active SKUs (2 to 12 in total) should stand side by side.",
            "Select the assets whose active SKUs (2 to 12) should stand side by side.",
            "Select two or more assets (Ctrl+click) to compare them.",
            "Select two or more assets (Ctrl+click) to compare suppliers.",
            "Supplier comparison",
            "Shelf lineup",
            "Close",
            "DESCRIPTIVE COMPARISON · NON-AUTHORITATIVE · NO RANKING OR RECOMMENDATION",
            "Does not establish supplier eligibility, compliance, quality, price, availability, "
            "or suitability.",
            "Field",
            "Provenance:",
            "Values retain their source units and are not normalized or ranked.",
            "SCHEMATIC PREVIEW · NOT PRODUCT GEOMETRY · NOT SHELF-FIT CERTIFICATION",
            "Schematic dimension-scaled silhouettes; not product geometry or shelf-fit certification.",
            "asset",
        }
        | {label for _, label in _FIELDS}
    )
    assert texts - set(i18n.TURKISH) == set()


def test_dialogs_follow_the_turkish_ui(tmp_path: Path) -> None:
    app = create_application(["packlab-library-compare-test"])
    view, service = _view(tmp_path)
    _sku(service, "bottle-a", "sku-a", PackagingSkuStatus.ACTIVE)
    _sku(service, "bottle-b", "sku-b", PackagingSkuStatus.ACTIVE)
    _select_all(view)
    i18n.set_language("tr")
    try:
        view.compare_button.click()
        app.processEvents()
        table = view.last_dialog.findChild(SupplierComparisonWidget)
        assert "SIRALAMA VEYA ÖNERİ YOK" in table.authority_label.text()
        assert table.table.horizontalHeaderItem(0).text() == "Alan"
        assert table.table.item(0, 0).text() == "Tedarikçi adı"
        assert "\nKaynak: " in table.table.item(0, 1).text()
        view.last_dialog.close()
        view.lineup_button.click()
        lineup = view.last_dialog.findChild(ShelfLineupWidget)
        assert "RAFA SIĞMA ONAYI DEĞİL" in lineup.authority_label.text()
        assert "→ varlık bottle-a / " in lineup.rows_label.text()
        view.last_dialog.close()
    finally:
        i18n.set_language("en")


def test_three_assets_fit_the_comparison_dialog_with_short_revision_headers(
    tmp_path: Path,
) -> None:
    app = create_application(["packlab-library-compare-test"])
    view, service = _view(tmp_path)
    store = service.audit_store
    store.create_asset(
        _asset(asset_id="bottle-c", display_name="Bottle C", supplier_id="supplier-c"),
        expected_state_revision=store.snapshot().state_revision,
        actor_id="operator-1",
        reason="test asset",
    )
    view.refresh()
    _select_all(view)
    assert len(view.selected_summaries()) == 3
    view.compare_button.click()
    app.processEvents()
    widget = view.last_dialog.findChild(SupplierComparisonWidget)
    table = widget.table
    widths = [table.columnWidth(c) for c in range(table.columnCount())]
    assert sum(widths) <= table.viewport().width(), widths  # no sideways scrolling for 3
    # sized against the real viewport of the opened dialog, not a pre-show guess
    share = (table.viewport().width() - widths[0]) // 3
    assert widths[1:] == [min(c, max(160, share)) for c in widget._content_widths[1:]], widths
    for column, summary in enumerate(view.selected_summaries(), 1):
        header = table.horizontalHeaderItem(column)
        assert header.toolTip() == summary.revision_id  # the exact id stays reachable
        head, tail = summary.revision_id.split(":")[1][:8], summary.revision_id[-8:]
        assert header.text().endswith(f"packaging-asset:{head}…{tail}")
    view.last_dialog.close()
