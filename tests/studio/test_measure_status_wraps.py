"""The Measure status line wraps a long file path instead of widening the page."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QLabel  # noqa: E402

from packlab_studio.measure_view import _StatusLabel  # noqa: E402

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
