"""A wrapped text label that a long file path or id cannot widen."""

from __future__ import annotations

import re

from PySide6 import QtGui
from PySide6.QtCore import Qt
from PySide6.QtGui import QContextMenuEvent, QGuiApplication, QKeyEvent, QKeySequence
from PySide6.QtWidgets import QLabel, QMenu, QWidget

from .i18n import tr

_BREAK = "\u200b"  # zero-width space: invisible, and a place where a line may wrap
# After a separator, and every 16 characters inside a long id (a 64-digit revision hash
# has no separator at all and was cut off at the edge instead).
_AFTER = re.compile(r"([\\/_:]|[0-9A-Za-z]{16}(?=[0-9A-Za-z]))")


class WrapLabel(QLabel):
    """A QLabel wraps only between words, and its widest word is its minimum width: one
    saved-file path pushed the rest of a page off the window. This label can also break
    after ``\\ / _ :`` and never sets the width of its page. ``text()`` and copied text are
    what was said, without the wrap points."""

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._said = ""
        self.setWordWrap(True)
        self.setMinimumWidth(1)  # whatever still cannot break is cut, never widens the page
        self.setText(text)

    def setText(self, text: str) -> None:
        self._said = text
        # Rich text is left alone: a break point inside a tag would show the tag.
        rich = self.textFormat() == Qt.TextFormat.RichText or (
            self.textFormat() == Qt.TextFormat.AutoText and QtGui.Qt.mightBeRichText(text)
        )
        super().setText(text if rich else _AFTER.sub(rf"\1{_BREAK}", text))

    def text(self) -> str:
        return self._said

    def clear(self) -> None:
        self.setText("")

    def copy_selection(self) -> None:
        QGuiApplication.clipboard().setText(self.selectedText().replace(_BREAK, ""))

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.matches(QKeySequence.StandardKey.Copy) and self.hasSelectedText():
            self.copy_selection()  # a pasted path must be the real path
            event.accept()
            return
        super().keyPressEvent(event)

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        selectable = Qt.TextInteractionFlag.TextSelectableByMouse
        if not self.textInteractionFlags() & selectable:
            super().contextMenuEvent(event)
            return
        menu = QMenu(self)
        copy = menu.addAction(tr("Copy"))
        copy.setEnabled(self.hasSelectedText())
        copy.triggered.connect(self.copy_selection)
        everything = menu.addAction(tr("Select All"))
        everything.triggered.connect(lambda: self.setSelection(0, len(QLabel.text(self))))
        menu.exec(event.globalPos())
