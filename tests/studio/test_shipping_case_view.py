from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication, QLabel

from packlab_studio import i18n
from packlab_studio.navigation import ROUTE_TEXT, Route
from packlab_studio.shipping_case_view import ShippingCaseView


@pytest.fixture()
def app() -> QApplication:
    return QApplication.instance() or QApplication([])  # type: ignore[return-value]


def test_case_page_designs_and_exports_svg_and_dxf(app: QApplication, tmp_path: Path) -> None:
    targets = iter([tmp_path / "case.svg", tmp_path / "case.dxf"])
    view = ShippingCaseView(destination_provider=lambda name, _filter: str(next(targets)))
    assert view.design is not None
    assert view.design.inside_mm == (250.0, 188.0, 175.0)
    assert "Units per case: 12" in view.summary.text()
    assert view.preview.pixmap() is not None and not view.preview.pixmap().isNull()

    view.count_layers.setValue(2)
    assert view.design.units_per_case == 24 and "Units per case: 24" in view.summary.text()
    view.grammage.setValue(500.0)
    assert "Blank mass" in view.summary.text()

    view.export_svg.click()
    view.export_dxf.click()
    assert (tmp_path / "case.svg").read_bytes().startswith(b"<?xml")
    assert view.design.revision_id in (tmp_path / "case.dxf").read_text("ascii")
    assert "Dieline saved" in view.status.text()


def test_invalid_input_disables_export_and_says_why(app: QApplication) -> None:
    view = ShippingCaseView(destination_provider=lambda *_: None)
    view.glue_tab.setValue(5.0)  # less than three board calipers
    assert view.design is None
    assert not view.export_svg.isEnabled() and not view.export_dxf.isEnabled()
    assert "glue_tab_out_of_range" in view.summary.text()
    view.glue_tab.setValue(35.0)
    assert view.export_svg.isEnabled()


def test_case_page_texts_are_translated(app: QApplication) -> None:
    title, description, _icon = ROUTE_TEXT[Route.SHIPPING_CASE]
    texts = {title, description}
    view = ShippingCaseView(destination_provider=lambda *_: None)
    for label in view.findChildren(QLabel):
        if label.text() and not label.text().startswith(("Units per case", "packlab")):
            texts.add(label.text())
    from PySide6.QtWidgets import QAbstractButton, QGroupBox

    texts |= {b.text() for b in view.findChildren(QAbstractButton) if b.text()}
    texts |= {g.title() for g in view.findChildren(QGroupBox)}
    texts.discard(view.summary.text())
    texts.discard(view.status.text())
    assert texts - set(i18n.TURKISH) == set()
