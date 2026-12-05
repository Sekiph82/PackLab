"""Shrink / stretch sleeve dialog (PL-0497) for the open Design Model on the Labels page.

Geometry: exact horizontal sections of the Design Model's own preview mesh (z-up mm, not the
label-snapped host), convex outline per height, all through ``packlab_core.sleeve_label``.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from packlab_core.sleeve_label import (
    SleeveDesign,
    SleeveLabelError,
    SleeveSource,
    SleeveSpec,
    SleeveStation,
    design_sleeve,
    sleeve_dieline_svg,
    sleeve_record_json,
    stations_from_mesh,
)

from .i18n import tr
from .wrap_label import WrapLabel

STATION_STEP_MM = 1.0
MIN_HEIGHT_MM = 5.0  # a z range below this means the mesh is not in millimetres

REFUSALS = {
    "mesh_not_in_millimetres": "the model is too small to be in millimetres.",
    "design_model_has_no_sections": "no horizontal sections were found in the model.",
    "sleeve_top_must_be_above_bottom": "the sleeve top must be above its bottom.",
    "sleeve_range_outside_the_stations": "the sleeve range is outside the model.",
    "sleeve_value_out_of_range": "a value is out of its allowed range.",
    "stretch_sleeve_needs_hold_stretch": "a stretch sleeve needs at least 1 % hold stretch.",
    "mesh_shape_invalid": "the model's mesh cannot be read.",
    "mesh_triangle_index_invalid": "the model's mesh cannot be read.",
}
# Typical starting values per sleeve type; the film supplier's declared values replace them.
KIND_DEFAULTS = {"shrink": (70.0, 3.0), "stretch": (20.0, 5.0)}


def mesh_stations(vertices: Any, triangles: Any) -> tuple[SleeveStation, ...]:
    """Stations every 1 mm, heights measured from the mesh's lowest point."""
    verts = np.asarray(vertices, dtype=float)
    if verts.ndim != 2 or verts.shape[1] != 3 or not len(verts):
        raise SleeveLabelError("mesh_shape_invalid")
    base = float(verts[:, 2].min())
    span = float(verts[:, 2].max()) - base
    if span < MIN_HEIGHT_MM:
        raise SleeveLabelError("mesh_not_in_millimetres")
    shifted = verts - np.array([0.0, 0.0, base])
    count = max(2, int(span / STATION_STEP_MM) + 1)
    # a hair inside the ends so the flat end caps do not count as sections
    heights = np.linspace(1e-3, span - 1e-3, count)
    stations = stations_from_mesh(shifted, triangles, heights)
    if len(stations) < 2:
        raise SleeveLabelError("design_model_has_no_sections")
    return stations


class SleeveDialog(QDialog):
    def __init__(
        self,
        stations: tuple[SleeveStation, ...],
        source: SleeveSource,
        part_name: str,
        choose_directory: Callable[[str], str],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("packlab.labels.sleeve-dialog")
        self.setWindowTitle(tr("Sleeve label") + f" · {part_name}")
        if len(stations) < 2:
            raise SleeveLabelError("design_model_has_no_sections")
        self.stations = stations
        self.source = source
        self.choose_directory = choose_directory
        self.design: SleeveDesign | None = None
        self._low, self._high = stations[0].height_mm, stations[-1].height_mm
        span = self._high - self._low
        self.kind = QComboBox(self)
        self.kind.setObjectName("packlab.sleeve.kind")
        self.kind.addItem(tr("Shrink sleeve (heat-shrink film)"), "shrink")
        self.kind.addItem(tr("Stretch sleeve (elastic film)"), "stretch")
        self.bottom = self._spin(self._low, self._high, self._low + 0.05 * span, "bottom")
        self.top = self._spin(self._low, self._high, self._high - 0.02 * span, "top")
        self.film = self._spin(1.0, 90.0, 70.0, "film", " %")
        self.seam = self._spin(2.0, 30.0, 8.0, "seam")
        self.clearance = self._spin(0.0, 20.0, 3.0, "clearance", " %")
        self.reserve = self._spin(0.0, 30.0, 5.0, "reserve", " %")
        self.film_label = QLabel(self)
        self.clearance_label = QLabel(self)
        form = QFormLayout()
        form.addRow(tr("Sleeve type"), self.kind)
        form.addRow(tr("Sleeve bottom (from base)"), self.bottom)
        form.addRow(tr("Sleeve top (from base)"), self.top)
        form.addRow(self.film_label, self.film)
        form.addRow(tr("Reserve kept from the film capacity"), self.reserve)
        form.addRow(tr("Seam overlap"), self.seam)
        form.addRow(self.clearance_label, self.clearance)
        self.summary = WrapLabel("", self)
        self.summary.setObjectName("packlab.sleeve.summary")
        self.status = WrapLabel("", self)
        self.status.setObjectName("packlab.sleeve.status")
        self.export_button = QPushButton(tr("Export sleeve dieline (SVG + JSON)…"), self)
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
                    "converter must confirm lay-flat, shrink or stretch and artwork pre-distortion."
                ),
                self,
            )
        )
        layout.addLayout(form)
        layout.addWidget(self.summary)
        layout.addLayout(buttons)
        layout.addWidget(self.status)
        self.kind.currentIndexChanged.connect(self._kind_changed)
        for spin in (self.bottom, self.top, self.film, self.seam, self.clearance, self.reserve):
            spin.valueChanged.connect(self.recompute)
        self.recompute()

    def _kind_changed(self) -> None:
        film, clearance = KIND_DEFAULTS[str(self.kind.currentData())]
        for spin, value in ((self.film, film), (self.clearance, clearance)):
            spin.blockSignals(True)
            spin.setValue(value)
            spin.blockSignals(False)
        self.recompute()

    def recompute(self) -> None:
        kind = str(self.kind.currentData())
        shrink = kind == "shrink"
        self.film_label.setText(
            tr("Film TD shrink (declared by the film supplier)")
            if shrink
            else tr("Film maximum stretch (declared by the film supplier)")
        )
        self.clearance_label.setText(
            tr("Slide-on clearance") if shrink else tr("Minimum hold stretch")
        )
        self.status.setText("")  # an earlier export line belongs to an earlier design
        # the spin boxes show one decimal: keep their rounded ends inside the model
        bottom = min(max(self.bottom.value(), self._low), self._high)
        top = min(max(self.top.value(), self._low), self._high)
        try:
            self.design = design_sleeve(
                SleeveSpec(
                    stations=self.stations,
                    source=self.source,
                    bottom_mm=bottom,
                    top_mm=top,
                    kind=kind,
                    film_capacity_pct=self.film.value(),
                    seam_overlap_mm=self.seam.value(),
                    clearance_pct=self.clearance.value(),
                    reserve_pct=self.reserve.value(),
                )
            )
        except SleeveLabelError as error:
            self.design = None
            code = str(error)
            self.summary.setText(tr("Cannot design this sleeve: ") + tr(REFUSALS.get(code, code)))
            self.export_button.setEnabled(False)
            return
        d = self.design
        word = tr("shrink") if shrink else tr("stretch")
        lines = [
            tr("Sleeve height: ") + f"{d.height_mm:.1f} mm",
            tr("Circumference: ")
            + f"{d.circumference_mm:.1f} mm · "
            + tr("lay-flat width: ")
            + f"{d.layflat_width_mm:.1f} mm",
            tr("Print width incl. seam: ") + f"{d.print_width_mm:.1f} mm",
            tr("Largest {word} needed: ").format(word=word)
            + f"{d.max_required_pct:.1f} % ("
            + tr("film with reserve: ")
            + f"{d.film_capacity_with_reserve_pct:.1f} %)",
            tr("The film can do it.")
            if d.feasible
            else tr("NOT feasible: the film cannot cover the largest change."),
        ]
        if d.obstructions_mm:
            lines.append(
                tr("NOT usable: the tube cannot pass the wider part above the sleeve at ")
                + f"{d.obstructions_mm[0]:.0f}-{d.obstructions_mm[-1]:.0f} mm"
            )
        if d.high_distortion_bands:
            spans = ", ".join(f"{a:.0f}-{b:.0f} mm" for a, b in d.high_distortion_bands)
            lines.append(tr("Artwork distorts strongly (over 30 %) at: ") + spans)
        lines.append(tr("Revision: ") + d.revision_id)
        self.summary.setText("\n".join(lines))
        self.export_button.setEnabled(True)

    def export(self) -> None:
        if self.design is None:
            return
        folder = self.choose_directory(tr("Export sleeve dieline to folder"))
        if not folder:
            return
        stem = f"sleeve-{self.design.revision_id.split(':')[-1][:12]}"
        svg, record = Path(folder) / f"{stem}.svg", Path(folder) / f"{stem}.json"
        try:
            svg.write_bytes(sleeve_dieline_svg(self.design))
            try:
                record.write_bytes(sleeve_record_json(self.design))
            except OSError:
                svg.unlink(missing_ok=True)  # never an SVG without its flags file
                raise
        except OSError as error:
            self.status.setText(tr("Export failed: ") + str(error))
            return
        self.status.setText(tr("Dieline saved: ") + f"{svg} + {record.name}")

    def _spin(
        self, low: float, high: float, value: float, name: str, suffix: str = " mm"
    ) -> QDoubleSpinBox:
        spin = QDoubleSpinBox(self)
        spin.setObjectName(f"packlab.sleeve.{name}")
        spin.setRange(low, high)
        spin.setDecimals(1)
        spin.setSuffix(suffix)
        spin.setValue(value)
        return spin


__all__ = ["REFUSALS", "SleeveDialog", "mesh_stations"]
