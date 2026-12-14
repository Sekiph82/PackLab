"""PL-0537: Automated Studio Setup guide page."""

from __future__ import annotations

import re

import pytest
from PySide6.QtWidgets import QApplication, QLabel

from packlab_core.station_formats import SUPPORTED_CAMERAS
from packlab_studio import i18n
from packlab_studio.navigation import NAVIGATION_GROUPS, ROUTE_FACTORIES, ROUTE_TEXT, Route
from packlab_studio.studio_setup_view import (
    CONNECTIONS,
    GUIDE_NOTE,
    SHOPPING,
    STEPS,
    StudioSetupView,
    format_lines,
)


@pytest.fixture()
def app() -> QApplication:
    from packlab_studio.app import create_application

    return create_application(["packlab-test"])


def test_page_is_first_in_the_scan_group(app: QApplication) -> None:
    group, routes = NAVIGATION_GROUPS[0]
    assert group == "Scan" and routes[0] is Route.STUDIO_SETUP
    assert isinstance(ROUTE_FACTORIES[Route.STUDIO_SETUP]({}), StudioSetupView)


def test_choice_switches_items_steps_and_format(app: QApplication) -> None:
    view = StudioSetupView()
    assert view.kind.currentData() == "iphone"
    shopping = " ".join(view.visible_texts(view.shopping))
    assert "PackLab Capture app" in shopping and "digiCamControl" not in shopping
    steps = view.visible_texts(view.steps)
    assert [int(re.match(r"(\d+)\.", s).group(1)) for s in steps] == list(range(1, len(steps) + 1))
    view.kind.setCurrentIndex(1)
    assert view.kind.currentData() == "camera"
    shopping = " ".join(view.visible_texts(view.shopping))
    assert "digiCamControl" in shopping and "shutter cable" in shopping
    assert "PackLab Capture app" not in shopping
    formats = [w.text() for w in view.format_box.findChildren(QLabel)]
    assert any("ISO: 100" in t for t in formats) and any("f/8" in t for t in formats)
    connections = " ".join(view.visible_texts(view.connections))
    assert "USB cable" in connections and "Same Wi-Fi network" not in connections


def test_camera_table_lists_and_searches_the_supported_cameras(app: QApplication) -> None:
    view = StudioSetupView()
    assert view.camera_table.rowCount() == len(SUPPORTED_CAMERAS)
    view.camera_search.setText("eos r6")
    assert view.camera_table.rowCount() == 1
    assert view.camera_table.item(0, 1).text() == "EOS R6"
    view.camera_search.setText("alpha 7")
    assert {view.camera_table.item(r, 2).text() for r in range(view.camera_table.rowCount())} == {
        "Wi-Fi only"
    }


def test_vendor_answers_are_attributed_not_claimed_as_tested(app: QApplication) -> None:
    vendor_rows = [row for row in SHOPPING if row[3].startswith("Vendor")]
    assert len(vendor_rows) >= 5  # jib, platter, power, tripod, PC: the vendor's word
    assert "not bought yet" in GUIDE_NOTE and "nothing has been tried" in GUIDE_NOTE
    head_and_jib = [row for row in CONNECTIONS if row[1] == "PC" and row[2] in {"Head", "Jib"}]
    assert len(head_and_jib) == 2  # separate connections, no jib-under-head set
    assert any("stop button" in row[1] for row in STEPS)


def test_every_page_text_has_a_turkish_entry() -> None:
    texts = {GUIDE_NOTE, *ROUTE_TEXT[Route.STUDIO_SETUP][:2]}
    for rows in (SHOPPING, CONNECTIONS, STEPS):
        for _kind, *strings in rows:
            texts.update(strings)
    i18n.set_language("en")
    for kind in ("iphone", "camera"):
        assert format_lines(kind)
    view_texts = {
        "Take the photos with", "iPhone", "Camera", "Shopping", "Connections",
        "Setup", "Recipe and format", "Cameras", "Shooting recipe",
        "Capture format", "Search model, e.g. EOS R6", "Make", "Model", "Connection",
        "Control", "Live view", "Bulb", "Record video", "Yes", "No", "USB", "Wi-Fi only", "Check the source",
        "main_1x", "locked_after_first_shot", "jpeg", "fixed_prime_or_fixed_zoom_position",
        "manual_set_once", "manual", "fixed_kelvin", "jpeg_plus_raw",
    }  # fmt: skip
    assert (texts | view_texts) - set(i18n.TURKISH) == set()


def test_turkish_page_builds(app: QApplication) -> None:
    i18n.set_language("tr")
    try:
        view = StudioSetupView()
        assert view.tabs.tabText(0) == "Alışveriş"
        # '&' in a tab title is a mnemonic marker and would vanish on screen
        assert all("&" not in view.tabs.tabText(i) for i in range(view.tabs.count()))
        assert "1,5 sn" in " ".join(format_lines("camera"))  # decimal comma
        view.kind.setCurrentIndex(1)
        assert any("Diyafram: f/8" in w.text() for w in view.format_box.findChildren(QLabel))
    finally:
        i18n.set_language("en")
