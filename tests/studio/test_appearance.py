"""PL-0538: Light / Dark / Follow Windows appearance."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QColor, QPalette

from packlab_studio.app import create_application
from packlab_studio.appearance import (
    APPEARANCE_KEY,
    apply_appearance,
    contrast_ratio,
    is_dark,
    normalize_appearance,
    requested_scheme,
    status_color,
)


@pytest.fixture()
def app():
    application = create_application(["test"])
    yield application
    apply_appearance("system")


def _assert_scheme(app, scheme: Qt.ColorScheme) -> None:
    assert requested_scheme() == scheme
    if app.platformName() == "windows":  # offscreen has no theme and ignores the hint
        assert app.styleHints().colorScheme() == scheme
        assert is_dark() == (scheme == Qt.ColorScheme.Dark)


def _palette(window: str) -> QPalette:
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor(window))
    return palette


def test_unknown_values_fall_back_to_follow_windows() -> None:
    assert normalize_appearance("dark") == "dark"
    assert normalize_appearance("purple") == "system"
    assert normalize_appearance(None) == "system"


def test_apply_sets_the_qt_color_scheme(app) -> None:
    assert apply_appearance("dark") == "dark"
    _assert_scheme(app, Qt.ColorScheme.Dark)
    assert apply_appearance("light") == "light"
    _assert_scheme(app, Qt.ColorScheme.Light)
    assert apply_appearance("bogus") == "system"
    assert requested_scheme() == Qt.ColorScheme.Unknown


@pytest.mark.parametrize("kind", ["error", "warning", "ok"])
@pytest.mark.parametrize("window", ["#f3f3f3", "#ffffff", "#202020", "#2b2b2b"])
def test_status_colours_meet_wcag_aa_on_both_backgrounds(kind: str, window: str) -> None:
    palette = _palette(window)
    assert contrast_ratio(status_color(kind, palette), QColor(window)) >= 4.5


def test_is_dark_reads_the_window_colour() -> None:
    assert is_dark(_palette("#202020"))
    assert not is_dark(_palette("#f3f3f3"))


def test_window_saves_and_restores_the_choice(app, tmp_path: Path) -> None:
    from packlab_studio.navigation import Route, SettingsView
    from packlab_studio.shell import StudioMainWindow

    settings = tmp_path / "studio.ini"
    window = StudioMainWindow(settings_path=settings)
    try:
        assert window.appearance == "system"
        window.appearance_actions["dark"].trigger()
        _assert_scheme(app, Qt.ColorScheme.Dark)
        view = window.route_stack.views[Route.SETTINGS]
        assert isinstance(view, SettingsView)
        assert view.appearance.currentData() == "dark"
        assert QSettings(str(settings), QSettings.Format.IniFormat).value(APPEARANCE_KEY) == "dark"
    finally:
        window.close()
    apply_appearance("system")
    again = StudioMainWindow(settings_path=settings)
    try:
        assert again.appearance == "dark"
        assert again.appearance_actions["dark"].isChecked()
        _assert_scheme(app, Qt.ColorScheme.Dark)
    finally:
        again.close()


@pytest.mark.parametrize(
    ("window", "text", "base"),
    [("#f3f3f3", "#000000", "#ffffff"), ("#1e1e1e", "#ffffff", "#2d2d2d")],
)
def test_navigation_headings_stay_readable_in_both_modes(app, window, text, base) -> None:
    from PySide6.QtWidgets import QListWidget, QListWidgetItem, QStyleOptionViewItem

    from packlab_studio.navigation import _HeadingDelegate

    palette = QPalette()
    for role, colour in (
        (QPalette.ColorRole.Window, window),
        (QPalette.ColorRole.WindowText, text),
        (QPalette.ColorRole.Base, base),
        (QPalette.ColorRole.Text, text),
    ):
        palette.setColor(role, QColor(colour))
    nav = QListWidget()
    nav.setPalette(palette)
    heading = QListWidgetItem("DESIGN")
    heading.setFlags(Qt.ItemFlag.NoItemFlags)
    nav.addItem(heading)
    option = QStyleOptionViewItem()
    option.initFrom(nav)
    _HeadingDelegate(nav).initStyleOption(option, nav.model().index(0, 0))
    shown = option.palette.color(QPalette.ColorRole.Text)
    # alpha-blend onto the list background, as it is painted
    solid = QColor(
        *(
            round(shown.alphaF() * f + (1 - shown.alphaF()) * b)
            for f, b in zip(shown.getRgb()[:3], QColor(base).getRgb()[:3], strict=True)
        )
    )
    assert contrast_ratio(solid, QColor(base)) >= 4.5


def test_artwork_is_shown_on_a_white_backing(app) -> None:
    from PySide6.QtGui import QPixmap

    from packlab_studio.appearance import on_paper

    clear = QPixmap(8, 8)
    clear.fill(Qt.GlobalColor.transparent)
    assert on_paper(clear).toImage().pixelColor(4, 4) == QColor("white")


def test_headings_are_drawn_enabled_and_pages_untouched(app) -> None:
    from PySide6.QtWidgets import QListWidget, QListWidgetItem, QStyle, QStyleOptionViewItem

    from packlab_studio.navigation import _HeadingDelegate

    nav = QListWidget()
    heading = QListWidgetItem("DESIGN")
    heading.setFlags(Qt.ItemFlag.NoItemFlags)
    page = QListWidgetItem("Labels")
    page.setData(Qt.ItemDataRole.UserRole, "labels")
    nav.addItem(heading)
    nav.addItem(page)
    delegate = _HeadingDelegate(nav)
    shown = []
    for row in (0, 1):
        option = QStyleOptionViewItem()
        option.initFrom(nav)
        before = QColor(option.palette.color(QPalette.ColorRole.Text))
        delegate.initStyleOption(option, nav.model().index(row, 0))
        shown.append((option, before))
    heading_option, _ = shown[0]
    assert heading_option.state & QStyle.StateFlag.State_Enabled
    page_option, page_before = shown[1]
    assert page_option.palette.color(QPalette.ColorRole.Text) == page_before
