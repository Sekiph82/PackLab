"""Studio Setup route (PL-0537, the automated photo studio guide): what to buy, how it connects, how to set it up.

A guide only: this page controls no device (the Capture Station page, PL-0531, will). It shows
the station for the chosen camera kind (iPhone or a camera), the 81-shot recipe and that
kind's capture format (``packlab_core.station_formats``), and digiCamControl's supported-camera
list with a search box. Open vendor questions stay marked as open.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from packlab_core.station_formats import (
    CAMERA_LIST_RETRIEVED,
    CAMERA_LIST_SOURCE,
    capture_format,
    find_cameras,
)
from packlab_core.station_recipe import owner_recipe

from .i18n import language, tr
from .wrap_label import WrapLabel

GUIDE_NOTE = (
    "Guide only: this page does not control any device. The station is not bought yet and the "
    "vendor's answers are pending (including delivery and price in Turkey), so items marked "
    "'to confirm' may change."
)

# (item, what it does, status); kind "all", "iphone" or "camera".
SHOPPING: tuple[tuple[str, str, str, str], ...] = (
    (
        "all",
        "edelkrone JibPLUS v2",
        "Moves the camera up and down for the five rings and, if the vendor confirms the reach, the top-down shot.",
        "To confirm: SDK control of the jib under the head (vendor question 1).",
    ),
    (
        "all",
        "edelkrone HeadPLUS v3",
        "Pan/tilt head on the jib; holds and aims the camera.",
        "Part of the PackShot MASTER set.",
    ),
    (
        "all",
        "edelkrone HeadONE + Turntable Module",
        "Turns the product in 16 steps of 22.5 degrees.",
        "To confirm: Medium or Large platter for 3.5 kg (vendor question 3).",
    ),
    (
        "all",
        "edelkrone Link Cable (jib to head)",
        "Optional cable between jib and head (about $15 on the vendor's site, 2026-12-14).",
        "To confirm: whether it makes them one unit for the SDK (vendor question 5).",
    ),
    (
        "all",
        "Stand or tripod for the jib, and power adapters",
        "Holds the jib beside the table; powers the units.",
        "To confirm with the vendor (vendor question 6).",
    ),
    (
        "all",
        "Windows PC with Bluetooth LE",
        "Runs PackLab Studio and the edelkrone SDK.",
        "To confirm: two Bluetooth connections at once (vendor question 4).",
    ),
    (
        "all",
        "Two soft continuous lights and a plain matte background",
        "Even light without hard shadows; a plain background makes the object outline easy to cut.",
        "Buy locally; no PackLab requirement on brand.",
    ),
    (
        "iphone",
        "iPhone with the PackLab Capture app",
        "Takes the photos; Studio presses the shutter over Wi-Fi.",
        "Already available.",
    ),
    (
        "iphone",
        "Phone holder for the head",
        "Fixes the iPhone on the head so it cannot slip.",
        "Buy locally.",
    ),
    (
        "camera",
        "A camera from the supported list, with a fixed lens",
        "Takes the photos; Canon and Nikon over USB, Sony over Wi-Fi only.",
        "Choose from the Supported cameras tab when the time comes.",
    ),
    (
        "camera",
        "USB cable for the camera and the free digiCamControl program",
        "Lets the PC fire the camera and receive each photo in a folder.",
        "Listed by digiCamControl, not tested by PackLab.",
    ),
    (
        "camera",
        "edelkrone shutter cable for your camera brand",
        "Backup trigger from the head (about $23 on sale, $29 regular; vendor's site 2026-12-14).",
        "Choose the brand on the vendor's product page.",
    ),
)

# (from, to, how); kind as above.
CONNECTIONS: tuple[tuple[str, str, str, str], ...] = (
    (
        "all",
        "PC",
        "Jib + head",
        "Bluetooth LE (edelkrone SDK). To confirm: one unit or two (vendor questions 1 and 5).",
    ),
    ("all", "PC", "HeadONE turntable", "Bluetooth LE, a second connection."),
    ("iphone", "iPhone", "PC", "Same Wi-Fi network; pair in Capture Inbox (PackLab Capture app)."),
    (
        "camera",
        "Camera",
        "PC",
        "USB cable (Sony: Wi-Fi); digiCamControl saves each photo to a watch folder.",
    ),
    ("camera", "Camera", "Head", "edelkrone shutter cable (backup trigger)."),
    ("all", "Lights", "Mains power", "Not connected to the PC."),
)

STEPS: tuple[tuple[str, str], ...] = (
    ("all", "Put the turntable on a steady table with the plain background behind it."),
    ("all", "Set the jib on its stand beside the table and mount the head on the jib."),
    ("iphone", "Fix the iPhone on the head with the phone holder, main (1x) lens free."),
    ("camera", "Mount the camera; plug in the USB cable (Sony: Wi-Fi) and the shutter cable."),
    ("all", "Switch the units on and close the edelkrone phone app (it blocks the PC)."),
    ("iphone", "Open PackLab Capture on the iPhone and pair it with Studio in Capture Inbox."),
    ("camera", "Start digiCamControl and set its download folder (the watch folder)."),
    (
        "camera",
        "Set the camera by hand to the format on the 'Recipe & format' tab (manual, fixed focus).",
    ),
    ("all", "Measure the rig (pivot height, arm length, distance to the platter) once."),
    ("all", "Put the A4 scale mat on the turntable for scale."),
    ("all", "Take a test shot and check focus, exposure and background."),
    ("all", "Start the 81-shot run on the Capture Station page (coming in a later version)."),
)

KINDS = (("iPhone", "iphone"), ("Camera", "camera"))


def _visible(kind: str, chosen: str) -> bool:
    return kind in {"all", chosen}


def _num(value: float) -> str:
    """A number as the page language writes it (Turkish: decimal comma)."""
    text = f"{value:g}"
    return text.replace(".", ",") if language() == "tr" else text


def format_lines(device_kind: str) -> list[str]:
    """The capture format as translated lines for the page."""
    fmt = capture_format(device_kind)
    lines = [
        tr("Lens: {value}").format(value=tr(fmt.lens)),
        tr("Focus: {value}").format(value=tr(fmt.focus)),
        tr("Exposure: {value}").format(value=tr(fmt.exposure)),
        tr("White balance: {value}").format(value=tr(fmt.white_balance)),
        tr("File format: {value}").format(value=tr(fmt.file_format)),
        tr("Wait after each move: {value} s").format(value=_num(fmt.settle_s)),
    ]
    if fmt.iso is not None:
        lines.append(tr("ISO: {value}").format(value=fmt.iso))
    if fmt.shutter_s is not None:
        lines.append(tr("Shutter: 1/{value} s").format(value=round(1 / fmt.shutter_s)))
    if fmt.aperture_f is not None:
        lines.append(tr("Aperture: f/{value}").format(value=_num(fmt.aperture_f)))
    if fmt.white_balance_k is not None:
        lines.append(tr("White balance: {value} K").format(value=fmt.white_balance_k))
    if fmt.shutter_hold_s is not None:
        lines.append(tr("Shutter cable signal: {value} s").format(value=_num(fmt.shutter_hold_s)))
    lines.append(tr("Starting values for a first test shot, not measured settings."))
    return lines


class StudioSetupView(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("packlab.route.studio-setup")
        layout = QVBoxLayout(self)
        note = WrapLabel(tr(GUIDE_NOTE))
        note.setObjectName("packlab.setup.note")
        layout.addWidget(note)

        choice = QHBoxLayout()
        choice.addWidget(QLabel(tr("Take the photos with")))
        self.kind = QComboBox()
        self.kind.setObjectName("packlab.setup.kind")
        for label, key in KINDS:
            self.kind.addItem(tr(label), key)
        choice.addWidget(self.kind)
        choice.addStretch(1)
        layout.addLayout(choice)

        self.tabs = QTabWidget()
        self.tabs.setObjectName("packlab.setup.tabs")
        layout.addWidget(self.tabs, 1)
        self.shopping = self._section(SHOPPING, "packlab.setup.shopping")
        self.connections = self._section(CONNECTIONS, "packlab.setup.connections")
        self.steps = self._section(STEPS, "packlab.setup.steps")
        self.tabs.addTab(self.shopping, tr("Shopping"))
        self.tabs.addTab(self.connections, tr("Connections"))
        self.tabs.addTab(self.steps, tr("Setup"))
        self.tabs.addTab(self._recipe_tab(), tr("Recipe & format"))
        self.tabs.addTab(self._cameras_tab(), tr("Cameras"))
        self.kind.currentIndexChanged.connect(self._apply_kind)
        self._apply_kind()

    # -- sections --------------------------------------------------------------------------
    def _section(self, rows: tuple[tuple[str, ...], ...], name: str) -> QWidget:
        page = QWidget()
        page.setObjectName(name)
        box = QVBoxLayout(page)
        for number, row in enumerate(rows, start=1):
            kind, *texts = row
            if len(texts) == 1:  # a numbered step; numbers are set when the kind changes
                label = WrapLabel(tr(texts[0]))
                label.setProperty("step_text", tr(texts[0]))
            elif len(texts) == 3 and name.endswith("shopping"):
                label = WrapLabel(
                    f"<b>{tr(texts[0])}</b><br>{tr(texts[1])}<br><i>{tr(texts[2])}</i>"
                )
            else:
                label = WrapLabel(f"<b>{tr(texts[0])} → {tr(texts[1])}</b>: {tr(texts[2])}")
            label.setTextFormat(
                Qt.TextFormat.RichText if len(texts) > 1 else Qt.TextFormat.PlainText
            )
            label.setProperty("kind", kind)
            label.setProperty("number", number)
            box.addWidget(label)
        box.addStretch(1)
        return page

    def _recipe_tab(self) -> QWidget:
        page = QWidget()
        form = QVBoxLayout(page)
        recipe = owner_recipe()
        rings = ", ".join(_num(e) for e in recipe.elevations_deg)
        summary = tr(
            "{rings} rings at {angles} degrees x {stops} turntable stops of {step} degrees, "
            "plus 1 top-down shot = {total} photos."
        ).format(
            rings=len(recipe.elevations_deg),
            angles=rings,
            stops=recipe.stops_per_ring,
            step=_num(recipe.platter_step_deg),
            total=recipe.shot_count,
        )
        recipe_box = QGroupBox(tr("Shooting recipe"))
        QVBoxLayout(recipe_box).addWidget(WrapLabel(summary))
        form.addWidget(recipe_box)
        self.format_box = QGroupBox(tr("Capture format"))
        self.format_layout = QFormLayout(self.format_box)
        form.addWidget(self.format_box)
        form.addStretch(1)
        return page

    def _cameras_tab(self) -> QWidget:
        page = QWidget()
        box = QVBoxLayout(page)
        source = WrapLabel(
            tr(
                "Source: {url} (retrieved {date}). Listed by digiCamControl, not tested by PackLab."
            ).format(url=CAMERA_LIST_SOURCE, date=CAMERA_LIST_RETRIEVED)
        )
        box.addWidget(source)
        self.camera_search = QLineEdit()
        self.camera_search.setObjectName("packlab.setup.camera-search")
        self.camera_search.setPlaceholderText(tr("Search model, e.g. EOS R6"))
        box.addWidget(self.camera_search)
        headers = ("Make", "Model", "Connection", "Control", "Live view", "Bulb", "Record video")
        self.camera_table = QTableWidget(0, len(headers))
        self.camera_table.setObjectName("packlab.setup.camera-table")
        self.camera_table.setHorizontalHeaderLabels([tr(h) for h in headers])
        self.camera_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.camera_table.verticalHeader().setVisible(False)
        # Stretch, not ResizeToContents: the table must never set the width of the page.
        self.camera_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.camera_table.horizontalHeader().setMinimumSectionSize(40)
        self.camera_table.setMinimumWidth(0)
        box.addWidget(self.camera_table, 1)
        self.camera_search.textChanged.connect(self._fill_cameras)
        self._fill_cameras()
        return page

    # -- behaviour -------------------------------------------------------------------------
    def _fill_cameras(self) -> None:
        cameras = find_cameras(self.camera_search.text())
        yes, no = tr("Yes"), tr("No")
        self.camera_table.setRowCount(len(cameras))
        for row, camera in enumerate(cameras):
            values = (
                camera.make,
                camera.model,
                {"usb": tr("USB"), "wifi": tr("Wi-Fi only")}.get(
                    camera.connection, tr("Check the source")
                ),
                *(yes if flag else no for flag in (
                    camera.control, camera.live_view, camera.bulb, camera.record_video
                )),
            )  # fmt: skip
            for column, value in enumerate(values):
                self.camera_table.setItem(row, column, QTableWidgetItem(value))

    def _apply_kind(self) -> None:
        chosen = str(self.kind.currentData())
        for page in (self.shopping, self.connections, self.steps):
            number = 0
            for label in page.findChildren(WrapLabel):
                visible = _visible(str(label.property("kind")), chosen)
                label.setVisible(visible)
                if visible and label.property("step_text"):
                    number += 1
                    label.setText(f"{number}. {label.property('step_text')}")
        while self.format_layout.rowCount():
            self.format_layout.removeRow(0)
        for line in format_lines(chosen):
            self.format_layout.addRow(WrapLabel(line))

    def visible_texts(self, page: QWidget) -> list[str]:
        """Texts of the rows shown for the current choice (for tests and the owner check)."""
        return [w.text() for w in page.findChildren(WrapLabel) if not w.isHidden()]


__all__ = ["CONNECTIONS", "SHOPPING", "STEPS", "StudioSetupView", "format_lines"]
