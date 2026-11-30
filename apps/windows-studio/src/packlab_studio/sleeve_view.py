"""Shrink sleeve dialog (PL-0497) for the open Design Model on the Labels page.

Geometry: exact horizontal sections of the Design Model mesh (z-up mm), convex outline per
height, all through ``packlab_core.sleeve_label``.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
from PySide6.QtWidgets import (
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from packlab_core.sleeve_label import (
    SleeveDesign,
    SleeveLabelError,
    SleeveSpec,
    SleeveStation,
    design_sleeve,
    sleeve_dieline_svg,
    stations_from_mesh,
)

from .i18n import tr
from .wrap_label import WrapLabel

STATION_STEP_MM = 1.0


def mesh_stations(vertices: Any, triangles: Any) -> tuple[SleeveStation, ...]:
    z = np.asarray(vertices, dtype=float)[:, 2]
    low, high = float(z.min()), float(z.max())
    count = max(2, int((high - low) / STATION_STEP_MM) + 1)
    # stay a hair inside the ends so the end caps (flat faces) do not count as sections
    heights = np.linspace(low + 1e-3, high - 1e-3, count)
    return stations_from_mesh(vertices, triangles, heights)


class SleeveDialog(QDialog):
    def __init__(
        self,
        stations: tuple[SleeveStation, ...],
        part_name: str,
        choose_directory: Callable[[str], str],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("packlab.labels.sleeve-dialog")
        self.setWindowTitle(tr("Shrink sleeve") + f" · {part_name}")
        if len(stations) < 2:
            raise SleeveLabelError("design_model_has_no_sections")
        self.stations = stations
        self.part_name = part_name
        self.choose_directory = choose_directory
        self.design: SleeveDesign | None = None
        low, high = stations[0].height_mm, stations[-1].height_mm
        self.bottom = self._spin(low, high, low + 0.05 * (high - low), "packlab.sleeve.bottom")
        self.top = self._spin(low, high, high - 0.02 * (high - low), "packlab.sleeve.top")
        self.film = self._spin(1.0, 90.0, 70.0, "packlab.sleeve.film-shrink", " %")
        self.seam = self._spin(2.0, 30.0, 8.0, "packlab.sleeve.seam")
        self.clearance = self._spin(0.0, 20.0, 3.0, "packlab.sleeve.clearance", " %")
        form = QFormLayout()
        form.addRow(tr("Sleeve bottom (from base)"), self.bottom)
        form.addRow(tr("Sleeve top (from base)"), self.top)
        form.addRow(tr("Film TD shrink (declared by the film supplier)"), self.film)
        form.addRow(tr("Seam overlap"), self.seam)
        form.addRow(tr("Slide-on clearance"), self.clearance)
        self.summary = WrapLabel("", self)
        self.summary.setObjectName("packlab.sleeve.summary")
        self.export_button = QPushButton(tr("Export sleeve dieline (SVG)…"), self)
        self.export_button.setObjectName("packlab.sleeve.export")
        self.export_button.clicked.connect(self.export)
        close = QPushButton(tr("Close"), self)
        close.clicked.connect(self.accept)
        buttons = QHBoxLayout()
        buttons.addWidget(self.export_button)
        buttons.addStretch(1)
        buttons.addWidget(close)
        layout = QVBoxLayout(self)
        layout.addWidget(
            WrapLabel(
                tr(
                    "Nominal design values from the Design Model (mm_unverified). The sleeve "
                    "converter must confirm lay-flat, shrink and artwork pre-distortion."
                ),
                self,
            )
        )
        layout.addLayout(form)
        layout.addWidget(self.summary)
        layout.addLayout(buttons)
        for spin in (self.bottom, self.top, self.film, self.seam, self.clearance):
            spin.valueChanged.connect(self.recompute)
        self.recompute()

    def recompute(self) -> None:
        try:
            self.design = design_sleeve(
                SleeveSpec(
                    stations=self.stations,
                    bottom_mm=self.bottom.value(),
                    top_mm=self.top.value(),
                    film_td_shrink_max_pct=self.film.value(),
                    seam_overlap_mm=self.seam.value(),
                    clearance_pct=self.clearance.value(),
                )
            )
        except SleeveLabelError as error:
            self.design = None
            self.summary.setText(tr("Cannot design this sleeve: ") + str(error))
            self.export_button.setEnabled(False)
            return
        d = self.design
        lines = [
            tr("Sleeve height: ") + f"{d.height_mm:.1f} mm",
            tr("Circumference: ")
            + f"{d.circumference_mm:.1f} mm · "
            + tr("lay-flat width: ")
            + f"{d.layflat_width_mm:.1f} mm",
            tr("Print width incl. seam: ") + f"{d.print_width_mm:.1f} mm",
            tr("Largest shrink needed: ") + f"{d.max_required_shrink_pct:.1f} %",
            tr("Film can do it (with 5 % margin).")
            if d.feasible
            else tr("NOT feasible: the film does not shrink enough for the narrowest part."),
        ]
        if d.high_distortion_bands:
            spans = ", ".join(f"{a:.0f}-{b:.0f} mm" for a, b in d.high_distortion_bands)
            lines.append(tr("Artwork distorts strongly (over 30 % shrink) at: ") + spans)
        lines.append(tr("Revision: ") + d.revision_id)
        self.summary.setText("\n".join(lines))
        self.export_button.setEnabled(True)

    def export(self) -> None:
        if self.design is None:
            return
        folder = self.choose_directory(tr("Export sleeve dieline SVG to folder"))
        if not folder:
            return
        name = f"sleeve-{self.design.revision_id.split(':')[-1][:12]}.svg"
        path = Path(folder) / name
        try:
            path.write_bytes(sleeve_dieline_svg(self.design))
        except OSError as error:
            self.summary.setText(self.summary.text() + "\n" + tr("Export failed: ") + str(error))
            return
        self.summary.setText(self.summary.text() + "\n" + tr("Dieline saved: ") + str(path))

    def _spin(
        self, low: float, high: float, value: float, name: str, suffix: str = " mm"
    ) -> QDoubleSpinBox:
        spin = QDoubleSpinBox(self)
        spin.setObjectName(name)
        spin.setRange(low, high)
        spin.setDecimals(1)
        spin.setSuffix(suffix)
        spin.setValue(value)
        return spin


__all__ = ["SleeveDialog", "mesh_stations"]
