"""The Measure status line wraps a long file path instead of widening the page."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QLabel  # noqa: E402
from tests.studio.test_measure_design import window  # noqa: E402,F401

from packlab_studio.measure_view import _StatusLabel  # noqa: E402
from packlab_studio.navigation import Route  # noqa: E402

PATH = (
    "C:\\Users\\owner\\Desktop\\PackLab\\projects\\default\\derived\\design_model\\"
    + "a" * 32
    + ".json"
)
SAID = f"Fit Design Model: detected OVAL. saved {PATH}; now the project's current Design Model."


def test_a_saved_file_path_does_not_set_the_width_of_the_status_line() -> None:
    _app = QApplication.instance() or QApplication([])
    plain = QLabel(SAID)
    plain.setWordWrap(True)
    label = _StatusLabel()
    label.setText(SAID)
    assert label.text() == SAID  # readers of the status see what was said
    assert label.minimumWidth() == 1
    # the path can break at its separators: the widest unbreakable piece is far narrower
    assert label.minimumSizeHint().width() < plain.minimumSizeHint().width() / 2
    narrow = label.heightForWidth(300)
    assert narrow > label.heightForWidth(2000) and narrow > label.fontMetrics().height() * 3


def test_long_texts_neither_widen_the_page_nor_squeeze_the_model(window) -> None:  # noqa: F811
    """In the real page: a long status and a long result text leave the page's minimum
    width alone and the model view a usable height (the results scroll instead)."""
    view = window.route_stack.views[Route.MEASURE_DESIGN]
    window.navigation.navigate(Route.MEASURE_DESIGN)
    window.resize(1400, 800)
    window.show()
    QApplication.processEvents()
    width = view.minimumSizeHint().width()
    view.status.setText(SAID * 3)
    view.results.setText("\n".join(f"line {i}: {SAID}" for i in range(40)))
    QApplication.processEvents()
    assert view.minimumSizeHint().width() == width
    assert view.viewer.height() >= 260
    assert view.width() <= window.width()
