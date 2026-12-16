"""PL-0530: correct capture-station object masks on the Mask Correction page.

A station scan's photos are listed with where each mask comes from (corrected, package,
made by keying out the backdrop, or none). The operator paints the object or erases to the
background with a round brush on the full-size mask, then saves it into the project
(``packlab_core.station_mask_corrections``); the next build uses it before the package's
mask and before a made one. The package itself is never changed.
"""

from __future__ import annotations

import hashlib
import zipfile
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import cv2
import numpy as np
from PySide6.QtCore import QPoint, QRect, Qt, Signal
from PySide6.QtGui import QColor, QImage, QMouseEvent, QPainter, QPaintEvent, QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from packlab_core.station_build import mask_path, read_station_run
from packlab_core.station_mask_corrections import (
    brush,
    corrections_dir,
    load_corrections,
    read_corrected_mask,
    remove_correction,
    reset_corrections,
    save_correction,
)
from packlab_core.station_masks import StationMaskError, backdrop_mask

from .i18n import tr
from .wrap_label import WrapLabel

EDITOR_ID = "studio-operator"
HEIC_SUFFIXES = (".heic", ".heif")  # OpenCV here cannot decode them
UNDO_LIMIT = 5  # full-size mask copies (a 12 MP photo is 12 MB each)
_ROLE = Qt.ItemDataRole.UserRole


def _decode(data: bytes, flags: int) -> np.ndarray:
    image = cv2.imdecode(np.frombuffer(data, np.uint8), flags | cv2.IMREAD_IGNORE_ORIENTATION)
    if image is None:
        raise StationMaskError("the photo cannot be read")
    return image


class StationMaskCanvas(QWidget):
    """The photo with the background tinted; drag to paint or erase with a round brush."""

    stroke = Signal(QPoint, QPoint)  # photo pixels, start and end of one drag step
    stroke_started = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(360, 270)
        self.setMouseTracking(False)
        self._photo: QPixmap | None = None
        self._overlay: QPixmap | None = None
        self._size = (0, 0)  # photo width, height
        self._last: QPoint | None = None

    def set_photo(self, photo: np.ndarray | None) -> None:
        if photo is None:
            self._photo = None
            self._size = (0, 0)
        else:
            rgb = cv2.cvtColor(photo, cv2.COLOR_BGR2RGB)
            height, width = rgb.shape[:2]
            image = QImage(rgb.data, width, height, 3 * width, QImage.Format.Format_RGB888)
            self._photo = QPixmap.fromImage(image.copy())
            self._size = (width, height)
        self._overlay = None
        self.update()

    def set_mask(self, mask: np.ndarray | None) -> None:
        """Tint the background (mask 0) red; drawn at the canvas size for speed."""
        target = self._target()
        if mask is None or target.width() < 1 or target.height() < 1:
            self._overlay = None
        else:
            small = cv2.resize(
                mask, (target.width(), target.height()), interpolation=cv2.INTER_NEAREST
            )
            rgba = np.zeros((*small.shape, 4), np.uint8)
            rgba[small < 128] = (220, 40, 40, 120)
            image = QImage(
                rgba.data,
                rgba.shape[1],
                rgba.shape[0],
                4 * rgba.shape[1],
                QImage.Format.Format_RGBA8888,
            )
            self._overlay = QPixmap.fromImage(image.copy())
        self.update()

    def _target(self) -> QRect:
        width, height = self._size
        if width < 1 or height < 1:
            return QRect()
        scale = min(self.width() / width, self.height() / height)
        shown_w, shown_h = max(1, int(width * scale)), max(1, int(height * scale))
        return QRect(
            (self.width() - shown_w) // 2, (self.height() - shown_h) // 2, shown_w, shown_h
        )

    def to_photo(self, point: QPoint) -> QPoint | None:
        target = self._target()
        if target.isEmpty():
            return None
        x = (point.x() - target.x()) * self._size[0] / target.width()
        y = (point.y() - target.y()) * self._size[1] / target.height()
        if not (0 <= x < self._size[0] and 0 <= y < self._size[1]):
            return None
        return QPoint(int(x), int(y))

    def paintEvent(self, _event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#202020"))
        target = self._target()
        if self._photo is not None and not target.isEmpty():
            painter.drawPixmap(target, self._photo)
            if self._overlay is not None:
                painter.drawPixmap(target, self._overlay)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        self._last = self.to_photo(event.position().toPoint())
        if self._last is not None:
            self.stroke_started.emit()
            self.stroke.emit(self._last, self._last)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._last is None or not event.buttons() & Qt.MouseButton.LeftButton:
            return
        point = self.to_photo(event.position().toPoint())
        if point is not None:
            self.stroke.emit(self._last, point)
            self._last = point

    def mouseReleaseEvent(self, _event: QMouseEvent) -> None:
        self._last = None


class StationMaskEditor(QWidget):
    """Photo list, brush canvas and save/remove of one station scan's corrected masks."""

    saved = Signal(str)  # image path
    build_requested = Signal(str, str)  # capture_id, package_sha256
    closed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("packlab.mask-correction.station")
        self.now: Callable[[], str] = lambda: datetime.now(UTC).isoformat(timespec="seconds")
        self._package: Path | None = None
        self._folder: Path | None = None
        self._capture_id = ""
        self._package_sha256 = ""
        self._masks_in_package: set[str] = set()
        self._image: str | None = None
        self._photo: np.ndarray | None = None
        self._mask: np.ndarray | None = None
        self._base = "blank"
        self._base_sha256: str | None = None
        self._undo: list[np.ndarray] = []
        self._dirty = False
        self._corrected: set[str] = set()
        self._flagged: set[str] = set()  # photos the build could not make a mask for
        self._damaged: str | None = None  # why the saved corrections cannot be read
        self._run_images: set[str] = set()
        # unsaved strokes are only dropped after a yes (tests replace this)
        self.confirm_discard: Callable[[str], bool] = lambda text: (
            QMessageBox.question(self, tr("Unsaved mask"), text) == QMessageBox.StandardButton.Yes
        )
        self.title = WrapLabel("", self)
        self.photos = QListWidget(self)
        self.photos.setObjectName("packlab.mask-correction.station.photos")
        self.photos.setMinimumWidth(220)
        self.canvas = StationMaskCanvas(self)
        self.canvas.setObjectName("packlab.mask-correction.station.canvas")
        self.mode = QComboBox(self)
        self.mode.addItem("Paint object", True)
        self.mode.addItem("Erase to background", False)
        self.brush_size = QSpinBox(self)
        self.brush_size.setRange(2, 400)
        self.brush_size.setValue(30)
        self.brush_size.setSuffix(" px")
        self.undo_button = QPushButton("Undo", self)
        self.save_button = QPushButton("Save mask", self)
        self.save_button.setObjectName("packlab.mask-correction.station.save")
        self.remove_button = QPushButton("Use automatic mask", self)
        self.build_button = QPushButton("Build again", self)
        self.close_button = QPushButton("Close", self)
        self.status = WrapLabel("", self)
        tools = QHBoxLayout()
        tools.addWidget(QLabel("Brush", self))
        tools.addWidget(self.mode)
        tools.addWidget(QLabel("Size", self))
        tools.addWidget(self.brush_size)
        tools.addWidget(self.undo_button)
        tools.addStretch(1)
        actions = QHBoxLayout()  # a second row: one row is wider than the page at 100 %
        actions.addWidget(self.save_button)
        actions.addWidget(self.remove_button)
        actions.addStretch(1)
        actions.addWidget(self.build_button)
        actions.addWidget(self.close_button)
        body = QHBoxLayout()
        body.addWidget(self.photos)
        body.addWidget(self.canvas, 1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.title)
        layout.addLayout(body, 1)
        layout.addLayout(tools)
        layout.addLayout(actions)
        layout.addWidget(self.status)
        self.photos.currentItemChanged.connect(self._selected)
        self.canvas.stroke_started.connect(self._begin_stroke)
        self.canvas.stroke.connect(self._stroke)
        self.undo_button.clicked.connect(self.undo)
        self.save_button.clicked.connect(self.save)
        self.remove_button.clicked.connect(self.remove)
        self.build_button.clicked.connect(self._build_again)
        self.close_button.clicked.connect(self.closed.emit)
        self._update_buttons()

    # -- opening -------------------------------------------------------------------------

    def open_scan(
        self,
        package: Path,
        capture_id: str,
        package_sha256: str,
        derived_root: Path,
        first: str | None = None,
        flagged: tuple[str, ...] = (),
    ) -> None:
        """List a station scan's photos; ``flagged`` ones (no mask could be made) come first."""
        if self._dirty and not self.confirm_discard(
            tr("Drop the unsaved changes to this photo's mask?")
        ):
            return
        run = read_station_run(package)
        if run is None:
            raise StationMaskError("this scan is not a capture-station run")
        self._package = package
        self._dirty = False
        self._folder = corrections_dir(derived_root, package_sha256)
        self._capture_id = capture_id
        self._package_sha256 = package_sha256
        self._masks_in_package = set(run.masked_images)
        self._run_images = {shot.image_path for shot in run.shots}
        self.title.setText(
            tr("Station masks of scan {scan}: red is ignored by the build.").format(
                scan=capture_id if len(capture_id) <= 24 else capture_id[:8]
            )
        )
        self.photos.blockSignals(True)
        self.photos.clear()
        images = [shot.image_path for shot in run.shots]
        ordered = [image for image in images if image in flagged] + [
            image for image in images if image not in flagged
        ]
        for image in ordered:
            item = QListWidgetItem(self.photos)
            item.setData(_ROLE, image)
        self.photos.blockSignals(False)
        self._flagged = set(flagged)
        self._refresh_labels()
        start = first if first in images else (ordered[0] if ordered else None)
        for row in range(self.photos.count()):
            if self.photos.item(row).data(_ROLE) == start:
                self.photos.setCurrentRow(row)
                break

    def _saved(self) -> dict:
        """The scan's saved corrections; a damaged manifest reads as none (and is noted)."""
        self._damaged = None
        try:
            saved = load_corrections(self._folder) if self._folder is not None else {}
        except StationMaskError as error:
            self._damaged = str(error)
            return {}
        stray = sorted(set(saved) - self._run_images)
        if stray:  # the build refuses these; only a reset clears them here
            self._damaged = f"{stray[0]} is not a photo of this run"
        return saved

    def _refresh_labels(self) -> None:
        corrected = self._saved()
        self._corrected = set(corrected)
        for row in range(self.photos.count()):
            item = self.photos.item(row)
            image = str(item.data(_ROLE))
            if image in corrected:
                state = tr("corrected")
            elif image in self._masks_in_package:
                state = tr("package mask")
            elif image in self._flagged:
                state = tr("no mask could be made")
            else:
                state = tr("made in the build")
            item.setText(f"{Path(image).name} - {state}")

    # -- one photo -----------------------------------------------------------------------

    def _selected(
        self, current: QListWidgetItem | None, previous: QListWidgetItem | None = None
    ) -> None:
        if current is None or self._package is None or self._folder is None:
            return
        if self._dirty and previous is not None and previous is not current:
            if not self.confirm_discard(tr("Drop the unsaved changes to this photo's mask?")):
                self.photos.blockSignals(True)
                self.photos.setCurrentItem(previous)
                self.photos.blockSignals(False)
                return
        image = str(current.data(_ROLE))
        note = ""
        try:
            if Path(image).suffix.lower() in HEIC_SUFFIXES:
                raise StationMaskError(
                    "HEIC photos cannot be corrected here yet; the package must bring their masks"
                )
            with zipfile.ZipFile(self._package) as archive:
                photo = _decode(archive.read(image), cv2.IMREAD_COLOR)
                saved = self._saved()
                self._corrected = set(saved)
                corrected = saved.get(image)
                mask: np.ndarray | None = None
                if corrected is not None:
                    try:
                        data = read_corrected_mask(self._folder, corrected)
                        mask, base = _decode(data, cv2.IMREAD_GRAYSCALE), "corrected"
                        base_sha = corrected.base_sha256
                        self._base = corrected.base
                    except StationMaskError as error:  # shown from its origin; save replaces it
                        note = tr(
                            "Your saved correction cannot be used ({error}); save a new one or "
                            "use the automatic mask."
                        ).format(error=tr(str(error)))
                if mask is None and image in self._masks_in_package:
                    data = archive.read(mask_path(image))
                    mask, base = _decode(data, cv2.IMREAD_GRAYSCALE), "package"
                    base_sha = hashlib.sha256(data).hexdigest()
                elif mask is None:
                    try:
                        mask, base = backdrop_mask(photo), "made"
                        # the digest of the PNG the build would write for this made mask
                        base_sha = hashlib.sha256(
                            cv2.imencode(".png", mask)[1].tobytes()
                        ).hexdigest()
                    except StationMaskError as error:  # start blank: everything ignored
                        mask, base, base_sha = np.zeros(photo.shape[:2], np.uint8), "blank", None
                        note = note or tr(
                            "No mask could be made ({error}); paint the object."
                        ).format(error=tr(str(error)))
        except (
            OSError,
            KeyError,
            zipfile.BadZipFile,
            StationMaskError,
            ValueError,
            cv2.error,
        ) as error:
            self.status.setText(
                tr("This photo cannot be opened: {error}").format(error=tr(str(error)))
            )
            self._image = self._photo = self._mask = None
            self.canvas.set_photo(None)
            self._update_buttons()
            return
        if self._damaged is not None:
            note = tr(
                "The saved mask corrections of this scan cannot be read ({error}). Use automatic "
                "mask clears them all; then save the masks again."
            ).format(error=self._damaged)
        if mask.shape != photo.shape[:2]:
            mask = cv2.resize(
                mask, (photo.shape[1], photo.shape[0]), interpolation=cv2.INTER_NEAREST
            )
        if base != "corrected":
            self._base = base
        self._base_sha256 = base_sha
        self._image, self._photo = image, photo
        self._mask = np.where(mask >= 128, np.uint8(255), np.uint8(0))
        self._undo.clear()
        self._dirty = False
        self.canvas.set_photo(photo)
        self.canvas.set_mask(self._mask)
        origin = {
            "corrected": tr("your saved correction"),
            "package": tr("the package's mask"),
            "made": tr("the mask the build makes by keying out the backdrop"),
            "blank": tr("an empty mask"),
        }[base]
        self.status.setText(
            note
            or tr("Showing {origin}. Paint the object, erase the rest, then Save mask.").format(
                origin=origin
            )
        )
        self._update_buttons()

    def _begin_stroke(self) -> None:
        if self._mask is None:
            return
        self._undo.append(self._mask.copy())
        del self._undo[:-UNDO_LIMIT]

    def _stroke(self, start: QPoint, end: QPoint) -> None:
        if self._mask is None:
            return
        brush(
            self._mask,
            (start.x(), start.y()),
            (end.x(), end.y()),
            max(1, self.brush_size.value() // 2),
            bool(self.mode.currentData()),
        )
        self._dirty = True
        self.canvas.set_mask(self._mask)
        self._update_buttons()

    def undo(self) -> None:
        if self._undo:
            self._mask = self._undo.pop()
            self._dirty = True
            self.canvas.set_mask(self._mask)
            self._update_buttons()

    def save(self) -> bool:
        if self._mask is None or self._image is None or self._folder is None:
            return False
        try:
            save_correction(
                self._folder,
                image_path=self._image,
                mask=self._mask,
                base=self._base,
                base_sha256=self._base_sha256,
                editor_id=EDITOR_ID,
                created_at=self.now(),
            )
        except (OSError, ValueError) as error:
            self.status.setText(tr("The mask was not saved: {error}").format(error=tr(str(error))))
            return False
        self._dirty = False
        self._refresh_labels()
        self.status.setText(
            tr("Saved. The next build of this scan uses this mask for {photo}.").format(
                photo=Path(self._image).name
            )
        )
        self._update_buttons()
        self.saved.emit(self._image)
        return True

    def _build_again(self) -> None:
        if self._dirty and not self.confirm_discard(
            tr("Build without the unsaved changes to this photo's mask?")
        ):
            return
        self.build_requested.emit(self._capture_id, self._package_sha256)

    def remove(self) -> None:
        if self._folder is None:
            return
        if self._damaged is not None:  # a damaged manifest: start the scan's corrections over
            if not self.confirm_discard(tr("Remove every saved mask correction of this scan?")):
                return
            try:
                reset_corrections(self._folder)
            except OSError as error:
                self.status.setText(
                    tr("The correction was not removed: {error}").format(error=error)
                )
                return
            self._dirty = False
            self._refresh_labels()
            current = self.photos.currentItem()
            if current is not None:
                self._selected(current)
            return
        if self._image is None:
            return
        try:
            removed = remove_correction(self._folder, self._image)
        except (OSError, ValueError) as error:
            self.status.setText(tr("The correction was not removed: {error}").format(error=error))
            return
        self._refresh_labels()
        current = self.photos.currentItem()
        if removed and current is not None:
            self._selected(current)
            self.status.setText(tr("The build goes back to the automatic mask for this photo."))

    def _update_buttons(self) -> None:
        has = self._mask is not None
        self.mode.setEnabled(has)
        self.brush_size.setEnabled(has)
        self.canvas.setEnabled(has)
        self.undo_button.setEnabled(has and bool(self._undo))
        self.save_button.setEnabled(has and self._dirty)
        self.remove_button.setEnabled(
            self._damaged is not None
            or (self._image is not None and self._image in self._corrected)
        )
        self.build_button.setEnabled(bool(self._package_sha256))

    @property
    def dirty(self) -> bool:
        return self._dirty
