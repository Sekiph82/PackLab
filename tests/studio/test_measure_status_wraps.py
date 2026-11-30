"""The Measure status line wraps a long file path instead of widening the page."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel  # noqa: E402
from tests.studio.test_measure_design import window  # noqa: E402,F401

from packlab_studio.navigation import Route  # noqa: E402
from packlab_studio.wrap_label import WrapLabel  # noqa: E402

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
    label = WrapLabel()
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


def test_copied_text_is_the_real_path_and_rich_text_is_left_alone() -> None:
    app = QApplication.instance() or QApplication([])
    label = WrapLabel(SAID)
    label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    label.setSelection(0, len(QLabel.text(label)))
    label.copy_selection()
    assert app.clipboard().text() == SAID  # no hidden characters in a pasted path
    rich = "<b>saved</b> to a/b_c:d"
    label.setText(rich)
    assert QLabel.text(label) == rich and label.text() == rich
    label.clear()
    assert label.text() == "" and QLabel.text(label) == ""


def test_every_page_line_that_can_show_a_path_wraps(window) -> None:  # noqa: F811
    """The same defect sat in the other pages' message lines."""
    names = [
        "packlab.measure.status",
        "packlab.measure.results",
        "packlab.measure.project-design",
        "packlab.export.status",
        "packlab.export.source-summary",
        "packlab.labels.status",
        "packlab.labels.model-summary",
        "packlab.families.details",
        "packlab.families.status",
        "packlab.scan-master.status",
        "packlab.scene.details",
    ]
    for name in names:
        label = window.findChild(QLabel, name)
        assert isinstance(label, WrapLabel), name
        label.setText(SAID)
        assert label.text() == SAID and label.minimumWidth() == 1, name
