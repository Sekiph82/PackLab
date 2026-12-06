"""Measure & Design route: object-only, scale, mm measurements, Scan Master, Design Model."""

from __future__ import annotations

import json
import os
import re
import threading
import uuid
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any, cast

import numpy as np
from PySide6.QtCore import QSettings, Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from packlab_core.calibration.mat_photo_check import mat_svg_path

from . import measure_design as md
from . import package_families as pf
from .closure_thread_view import ClosureThreadDialog
from .i18n import tr
from .model_viewer import MODEL_FILTER, POINT_DISPLAY_BUDGET, ModelViewerView
from .scan_master_promotion import ScanMasterPromotionAction, ScanMasterPromotionRequest
from .viewport import MeshGeometry, PointCloudGeometry, SceneObjectKind, ViewportService
from .wrap_label import WrapLabel

BAR_SETTING = "calibration/mat_bar_measured_mm"
STEP_FILTER = "STEP (*.step *.stp)"
_DESIGN_COLOR = "design"
OWN_DENSITY = "Own density"
NECK_CATALOGUE_SETTING = "neck/finish_catalogue"  # per user, never in the project


def ask_weighing(parent: QWidget) -> dict[str, Any] | None:
    """The owner's two kitchen-scale weighings and the material (PL-0488)."""
    from packlab_core.interior_from_weighing import MATERIAL_DENSITY_G_CM3

    dialog = QDialog(parent)
    dialog.setWindowTitle(tr("Interior from weighing"))
    form = QFormLayout(dialog)
    form.addRow(
        WrapLabel(
            tr(
                "Weigh the part empty, clean and dry, without cap or label; then fill it with "
                "water to the brim and weigh again. The interior is derived from these "
                "weighings and the saved Design Model, never measured."
            )
        )
    )
    material = QComboBox()
    for name, standard in MATERIAL_DENSITY_G_CM3.items():
        material.addItem(f"{name} ({standard:g} g/cm³)", name)
    material.addItem(tr(OWN_DENSITY), OWN_DENSITY)
    density = QDoubleSpinBox()
    density.setRange(0.5, 3.0)
    density.setDecimals(3)
    density.setValue(1.0)
    density.setSuffix(" g/cm³")
    density.setEnabled(False)
    material.currentIndexChanged.connect(
        lambda _index: density.setEnabled(material.currentData() == OWN_DENSITY)
    )
    empty, filled = QDoubleSpinBox(), QDoubleSpinBox()
    for spin in (empty, filled):
        spin.setRange(0.0, 100000.0)
        spin.setDecimals(1)
        spin.setSuffix(" g")
    material.setObjectName("packlab.measure.weighing-material")
    density.setObjectName("packlab.measure.weighing-density")
    empty.setObjectName("packlab.measure.weighing-empty")
    filled.setObjectName("packlab.measure.weighing-filled")
    form.addRow(tr("Material"), material)
    form.addRow(tr("Density"), density)
    form.addRow(tr("Empty mass"), empty)
    form.addRow(tr("Mass filled with water to the brim"), filled)
    buttons = QDialogButtonBox(
        QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
    )
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    form.addRow(buttons)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    own = material.currentData() == OWN_DENSITY
    return {
        "material": "own" if own else str(material.currentData()),
        "density_g_cm3": density.value() if own else None,
        "empty_mass_g": empty.value(),
        "filled_mass_g": filled.value(),
    }


def _weighing_text(record: dict[str, Any]) -> str:
    inputs = record.get("inputs") or {}
    text = tr(
        "Interior from weighing (DERIVED, not measured): {inner:.1f} ml inside; mean wall "
        "{wall:.2f} mm ({material}, {density:g} g/cm³); the outer model holds {cavity:.1f} ml "
        "besides the wall ({mismatch:+.1%})"
    ).format(
        inner=float(record["inner_volume_ml"]),
        wall=float(record["mean_wall_thickness_mm"]),
        material=inputs.get("material"),
        density=float(inputs.get("density_g_cm3", 0.0)),
        cavity=float(record["cavity_from_outer_ml"]),
        mismatch=float(record["mismatch"]),
    )
    return "\n".join([text, *(f"⚠ {item}" for item in record.get("warnings", ()))])


NECK_COLUMNS = ("name", "t_diameter_mm", "h_height_mm", "source")


def ask_neck_catalogue(parent: QWidget, rows: list[dict[str, Any]]) -> list[dict[str, str]] | None:
    """The owner's own neck finishes (name, T, H, source) from their datasheets (PL-0488 b).

    PackLab embeds no finish standard; the rows are kept per user, not in the project."""
    dialog = QDialog(parent)
    dialog.setWindowTitle(tr("Neck finish"))
    form = QFormLayout(dialog)
    form.addRow(
        WrapLabel(
            tr(
                "Enter the neck finishes you use, copied from their datasheets: T is the thread "
                "outside diameter, H the height from the top of the neck down to the support "
                "ring or shoulder, both in mm. The saved Design Model's neck is matched against "
                "them; the result is derived from the fit, never measured."
            )
        )
    )
    table = QTableWidget(len(rows) + 3, len(NECK_COLUMNS))
    table.setObjectName("packlab.measure.neck-catalogue")
    table.setHorizontalHeaderLabels(
        [tr("Name"), tr("T (mm)"), tr("H (mm)"), tr("Source (datasheet)")]
    )
    for row, item in enumerate(rows):
        for column, key in enumerate(NECK_COLUMNS):
            table.setItem(row, column, QTableWidgetItem(str(item.get(key, ""))))
    add = QPushButton(tr("Add row"))
    add.clicked.connect(lambda: table.insertRow(table.rowCount()))
    form.addRow(table)
    form.addRow(add)
    buttons = QDialogButtonBox(
        QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
    )
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    form.addRow(buttons)
    dialog.resize(640, 360)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    return [
        {
            key: (cell.text().strip() if (cell := table.item(row, column)) else "")
            for column, key in enumerate(NECK_COLUMNS)
        }
        for row in range(table.rowCount())
    ]


def _neck_catalogue(rows: list[dict[str, str]]) -> list[Any]:
    """Owner rows -> CatalogueFinish; blank rows are skipped, a bad row is refused."""
    from packlab_core.neck_finish_match import CatalogueFinish, NeckFinishMatchError

    finishes = []
    for row in rows:
        if not any(str(row.get(key, "")).strip() for key in NECK_COLUMNS):
            continue
        name = str(row.get("name", "")).strip()
        try:
            t, h = (float(str(row.get(key, "")).replace(",", ".")) for key in NECK_COLUMNS[1:3])
        except ValueError:
            raise NeckFinishMatchError(
                "catalogue_entry_invalid", f"{name or '?'}: T and H must be numbers in mm"
            ) from None
        finishes.append(CatalogueFinish(name, t, h, str(row.get("source", "")).strip()))
    if not finishes:
        raise NeckFinishMatchError(
            "catalogue_empty",
            "no finishes in the catalogue: enter the finishes you use from their datasheets",
        )
    return finishes


def _neck_text(record: dict[str, Any]) -> str:
    candidates = record["candidates"]
    best = candidates[0]
    head = tr(
        "Neck finish (DERIVED from the fitted Design Model, not measured): T {t:.1f} mm, "
        "H {h:.1f} mm"
    ).format(t=float(record["neck_t_diameter_mm"]), h=float(record["neck_h_height_mm"]))
    if record["status"] == "matched":
        tail = tr("matches {name} (T {dt:+.1f} mm, H {dh:+.1f} mm)").format(
            name=best["name"], dt=float(best["delta_t_mm"]), dh=float(best["delta_h_mm"])
        )
    elif record["status"] == "ambiguous":
        tail = tr("ambiguous: {first} or {second}; check the neck with a caliper").format(
            first=best["name"], second=candidates[1]["name"]
        )
    else:
        tail = tr(
            "no finish in your catalogue within ±{tt:.1f} mm T / ±{th:.1f} mm H; nearest {name}"
        ).format(
            tt=float(record["tolerance_t_mm"]),
            th=float(record["tolerance_h_mm"]),
            name=best["name"],
        )
    return f"{head}: {tail}"


def _display(points: np.ndarray) -> tuple[tuple[float, float, float], ...]:
    """Normalized z-up -> viewer y-up.

    A proper rotation (det +1, never a mirror): +Z up -> viewer +Y, the front +Y
    (coordinate_frame.FRONT_AXIS) -> viewer +Z toward the default camera, so the
    front faces the owner and +X reads to the viewer's left, as seen from outside.
    """
    return tuple((float(-x), float(z), float(y)) for x, y, z in points)


def _dims(design: md.DesignState | pf.FamilyDesign) -> tuple[float, float, float]:
    """(height, width, depth) mm_unverified; a revolved model has width == depth."""
    if isinstance(design, md.DesignState):
        return design.height, design.diameter, design.diameter
    values = design.parameters
    return float(values["height"]), float(values["width"]), float(values["depth"])


def _edited(
    design: md.DesignState | pf.FamilyDesign, height: float, width: float, depth: float, actor: str
) -> md.DesignState | pf.FamilyDesign:
    """``design`` with new dimensions (no widgets: runs on a worker thread too)."""
    if isinstance(design, md.DesignState):
        return md.edit_dimensions(design, height=height, diameter=width, actor_id=actor)
    if (height, width, depth) == _dims(design):
        return design
    return pf.edit(design, {"height": height, "width": width, "depth": depth}, actor_id=actor)


def _size_text(design: md.DesignState | pf.FamilyDesign) -> str:
    height, width, depth = _dims(design)
    if isinstance(design, md.DesignState):
        return f"H {height:.2f}, Ø {width:.2f} mm_unverified"
    return f"H {height:.2f}, W {width:.2f} × D {depth:.2f} mm_unverified"


def _colors(colors: np.ndarray | None, count: int) -> tuple[tuple[int, int, int], ...]:
    if colors is None or len(colors) != count:
        return ()
    values = np.clip(np.asarray(colors) * 255, 0, 255).astype(int)
    return tuple((int(r), int(g), int(b)) for r, g, b in values)


# A scale worked out for the isolated object: (scale, upright mm frame, its point cloud).
_Scaled = tuple[md.ScaleResult, md.Frame, PointCloudGeometry]


def _scaled(
    model: md.LoadedModel, isolation: md.Isolation, scale: md.ScaleResult, project_id: str
) -> _Scaled:
    """The object in its upright mm frame for ``scale``. Changes nothing: safe on a worker."""
    frame = md.build_frame(model, isolation, scale, project_id=project_id)
    points = frame.apply(model.points[isolation.object_indices])
    colors = None if model.colors is None else model.colors[isolation.object_indices]
    return scale, frame, PointCloudGeometry(_display(points), _colors(colors, len(points)))


class MeasureDesignView(QWidget):
    """Buttons call ``measure_design``; core owns every authority decision."""

    draft_changed = Signal()  # unsaved Design Model edits exist (autosave trigger)
    draft_saved = Signal()  # the edits were saved as a project Design Model revision
    # A finished background fit: (job, promotion text, (design, detected) or the error).
    _fit_done = Signal(object, str, object)
    # Fit works out the shape on a worker thread. False runs it in place (tests that press
    # the button and read the result in one go); both ways share every other step.
    background_fit = True
    # A finished background step: (token, result or the error).
    _step_done = Signal(object, object)
    # Opening a model (2.3 s on a real bottle), 1. Isolate object (3.5-4.4 s) and 2. Scale
    # from mat markers (42 s) work on a worker thread too. False runs them in place.
    background = True

    def __init__(
        self,
        project_manager: Any = None,
        *,
        file_chooser: Callable[[QWidget], str] | None = None,
        save_chooser: Callable[[QWidget, str], str] | None = None,
        settings: QSettings | None = None,
    ) -> None:
        super().__init__()
        self.setObjectName("packlab.view.measure-design")
        self.project_manager = project_manager
        self._choose_file = file_chooser or (
            lambda parent: QFileDialog.getOpenFileName(
                parent, "Open built model", "", MODEL_FILTER
            )[0]
        )
        self._choose_save = save_chooser or (
            lambda parent, name: QFileDialog.getSaveFileName(parent, "Save", name)[0]
        )
        self._choose_mat_save: Callable[[QWidget, str], str] = lambda parent, name: (
            QFileDialog.getSaveFileName(parent, "Save printable mat", name, "SVG (*.svg)")[0]
        )
        self.settings = settings or QSettings()
        self.model: md.LoadedModel | None = None
        self.mesh_model: md.LoadedModel | None = None
        self.cameras: tuple[md.CameraPose, ...] = ()
        self.workspace: tuple[Path, Path] | None = None
        self.isolation: md.Isolation | None = None
        self.scale: md.ScaleResult | None = None
        self.frame: md.Frame | None = None
        self.measurements: md.Measurements | None = None
        self.scan_master: Any = None
        # Revolved model (round) or lofted section model (oval / rounded rectangle).
        self.design: md.DesignState | pf.FamilyDesign | None = None
        # What the project's saved Design Model is ("fitted", "standalone", "unreadable" or
        # None); it may not be open in this editor, which has no way to open a saved one.
        self._project_design_kind: str | None = None
        # The measured frame that was promoted and the Scan Master revision it became.
        self._promoted: tuple[md.Frame, str] | None = None
        self._model_project: str | None = None  # project the loaded model was opened in
        self._saved: tuple[str, str] | None = None  # (revision id, status) of the last save
        # The fit in flight: (token, Scan Master revision id, project id, part), or None.
        self._fit_job: tuple[object, str, str | None, str | None] | None = None
        self._fit_done.connect(self._fit_finished)
        # The step in flight: (token, label, what to do with its result, the project and
        # the model it was started for), or None.
        self._step: tuple[object, str, Callable[[Any], str], str, object] | None = None
        self._step_done.connect(self._step_finished)
        self.saved_design_path: Path | None = None
        self.dirty = False
        self._project_seen: str | None = None
        self._companion: Path | None = None
        # PL-0485: the Scene panel's selected part cloud, used instead of the latest build.
        self.part_provider: Callable[[], Path | None] | None = None
        self.part_label: str | None = None  # selected Scene part, None = no selection
        self.part_record: dict[str, Any] | None = None  # set when a combined part is loaded
        # PL-0487: Scene part key (closure/body/assembled) and the part the loaded model is.
        self.part_key: str | None = None
        self.loaded_part: str | None = None

        self.viewer = ModelViewerView()
        self.viewer.open_button.hide()
        self.viewer.reload_button.hide()

        def button(text: str, name: str, slot: Callable[[], object]) -> QPushButton:
            widget = QPushButton(text)
            widget.setObjectName(f"packlab.measure.{name}")
            widget.clicked.connect(slot)
            return widget

        self.open_button = button("Open built model…", "open", self.open_model)
        self.latest_button = button(
            "Use latest project build", "latest", lambda: self.use_latest_build()
        )
        # Brings the last loaded model back (also after a restart): per project in QSettings.
        self.reload_button = button("Reload last model", "reload", lambda: self.reload_last())
        # A newer build offered by the Build page while a model is open here.
        self.offered_build: Path | None = None
        self.newer_button = button(
            tr("A newer build is available — Load it"), "newer", lambda: self.load_offered()
        )
        self.newer_button.hide()
        self.isolate_button = button("1. Isolate object", "isolate", self.isolate)
        self.bar_mm = QDoubleSpinBox()
        self.bar_mm.setRange(80.0, 120.0)
        self.bar_mm.setDecimals(2)
        self.bar_mm.setSuffix(" mm")
        self.bar_mm.setValue(float(str(self.settings.value(BAR_SETTING, md.MAT_REFERENCE_BAR_MM))))
        self.bar_mm.valueChanged.connect(lambda value: self.settings.setValue(BAR_SETTING, value))
        self.marker_button = button(
            "2. Scale from mat markers", "marker-scale", self.scale_from_markers
        )
        self.save_mat_button = button(
            "Save printable mat (A4 SVG)…", "save-mat", self.save_printable_mat
        )
        self.point_a = QLineEdit()
        self.point_b = QLineEdit()
        self.known_mm = QDoubleSpinBox()
        self.known_mm.setRange(0.0, 5000.0)
        self.known_mm.setDecimals(2)
        self.known_mm.setSuffix(" mm")
        self.manual_button = button("Use manual reference", "manual-scale", self.scale_manually)
        self.measure_button = button("3. Measure (mm)", "measure", self.measure)
        self.report_button = button("Export dimension report…", "report", self.export_report)
        self.actor = QLineEdit(os.environ.get("USERNAME") or os.environ.get("USER") or "owner")
        self.reason = QLineEdit("Isolated, scaled jar from the built model.")
        self.promote_button = button("Promote Scan Master", "promote", self.promote)
        self.fit_button = button("4. Fit Design Model", "fit", self.fit_design)
        self.fit_button.setToolTip(
            tr(
                "One step: promotes the measured part to the Scan Master if needed, detects "
                "the section shape (round, oval, rounded rectangle), builds the Design Model "
                "and saves it to the project."
            )
        )
        self.height_mm = QDoubleSpinBox()
        self.diameter_mm = QDoubleSpinBox()
        self.depth_mm = QDoubleSpinBox()  # short side of a non-round section
        for spin in (self.height_mm, self.diameter_mm, self.depth_mm):
            spin.setRange(1.0, 2000.0)
            spin.setDecimals(2)
            spin.setSuffix(" mm")
        self.apply_button = button("Apply dimensions", "apply", self.apply_dimensions)
        self.save_button = button("Save Design Model revision", "save", self.save_design)
        # PL-0524: neck finish / closure thread on a revolved (round) Design Model only.
        self.closure_button = button(
            tr("Neck finish / closure…"), "closure", self.open_closure_dialog
        )
        self.closure_dialog: ClosureThreadDialog | None = None
        self._choose_directory: Callable[[str], str] = lambda title: (
            QFileDialog.getExistingDirectory(self, title)
        )
        # Visible reason under the closure button: a disabled button's tooltip is easy to miss.
        self.closure_hint = WrapLabel("")
        self.closure_hint.setObjectName("packlab.measure.closure-hint")
        self.closure_hint.setWordWrap(True)
        # PL-0498: a supplier/CAD STEP file kept with the current Design Model as reference.
        self.step_button = button(
            tr("Attach STEP reference…"), "step-reference", self.attach_step_reference
        )
        self._choose_step: Callable[[QWidget], str] = lambda parent: QFileDialog.getOpenFileName(
            parent, tr("Attach STEP reference"), "", STEP_FILTER
        )[0]
        # PL-0488: interior from two kitchen-scale weighings and the saved Design Model.
        self.weighing_button = button(
            tr("Interior from weighing…"), "weighing", self.interior_from_weighing
        )
        self._ask_weighing: Callable[[QWidget], dict[str, Any] | None] = ask_weighing
        # PL-0488 (b): neck finish of the saved Design Model against the owner's catalogue.
        self.neck_button = button(
            tr("Match neck to catalogue…"), "neck-finish", self.neck_finish_match
        )
        self._ask_neck_catalogue: Callable[
            [QWidget, list[dict[str, Any]]], list[dict[str, str]] | None
        ] = ask_neck_catalogue
        self.project_design = WrapLabel("")
        self.project_design.setObjectName("packlab.measure.project-design")
        self.project_design.setWordWrap(True)
        for spin in (self.height_mm, self.diameter_mm, self.depth_mm):
            spin.valueChanged.connect(lambda _value: self._mark_dirty())
        self.results = WrapLabel("Open the built model (dense PLY or textured OBJ).")
        self.results.setObjectName("packlab.measure.results")
        self.results.setWordWrap(True)
        self.results.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.status = WrapLabel()
        self.status.setObjectName("packlab.measure.status")

        scale_box = QGroupBox("Scale and upright")
        scale_form = QFormLayout(scale_box)
        scale_form.addRow(self.save_mat_button)
        scale_form.addRow("Mat print check: 100 mm bar measures", self.bar_mm)
        scale_form.addRow(self.marker_button)
        scale_form.addRow("Manual point A (model units x, y, z)", self.point_a)
        scale_form.addRow("Manual point B", self.point_b)
        scale_form.addRow("Known A-B length", self.known_mm)
        scale_form.addRow(self.manual_button)
        scan_box = QGroupBox("Scan Master")
        scan_form = QFormLayout(scan_box)
        scan_form.addRow("Actor", self.actor)
        scan_form.addRow("Reason", self.reason)
        scan_form.addRow(self.promote_button)
        design_box = QGroupBox("Design Model (editable)")
        design_form = QFormLayout(design_box)
        design_form.addRow(self.project_design)
        design_form.addRow(self.fit_button)
        design_form.addRow("Height", self.height_mm)
        design_form.addRow(tr("Diameter / width (long side)"), self.diameter_mm)
        design_form.addRow(tr("Depth (short side, non-round only)"), self.depth_mm)
        design_form.addRow(self.apply_button)
        design_form.addRow(self.save_button)
        design_form.addRow(self.closure_button)
        design_form.addRow(self.closure_hint)
        design_form.addRow(self.step_button)
        design_form.addRow(self.weighing_button)
        design_form.addRow(self.neck_button)

        controls = QWidget()
        column = QVBoxLayout(controls)
        for widget in (
            self.open_button,
            self.latest_button,
            self.reload_button,
            self.newer_button,
            self.isolate_button,
            scale_box,
            self.measure_button,
            self.report_button,
            scan_box,
            design_box,
        ):
            column.addWidget(widget)
        column.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidget(controls)
        scroll.setWidgetResizable(True)
        scroll.setMinimumWidth(380)
        layout = QHBoxLayout(self)
        layout.addWidget(scroll)
        right = QVBoxLayout()
        right.addWidget(self.status)
        right.addWidget(self.viewer, 3)
        # Long status and result texts must not squeeze the model to a strip: the model
        # keeps a usable height and the results scroll in what is left.
        self.viewer.setMinimumHeight(260)
        results_scroll = QScrollArea()
        results_scroll.setObjectName("packlab.measure.results-scroll")
        results_scroll.setWidget(self.results)
        results_scroll.setWidgetResizable(True)
        results_scroll.setFrameShape(QFrame.Shape.NoFrame)
        results_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.results.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        right.addWidget(results_scroll, 1)
        layout.addLayout(right, 1)
        self._sync_buttons()
        if hasattr(project_manager, "add_listener"):
            project_manager.add_listener(lambda _metadata: self.refresh_project_design())
        self.refresh_project_design()

    # ------------------------------------------------------------ helpers

    def _mark_dirty(self) -> None:
        if self.design is not None:
            self.dirty = True
            self.draft_changed.emit()

    def refresh_project_design(self) -> None:
        """Show the project's current Design Model (authority state); reset on project switch."""

        manager = self.project_manager
        current = getattr(manager, "current", None)
        project_id = None if current is None else current.project_id
        if project_id != self._project_seen:
            self._project_seen = project_id
            self.design, self.dirty = None, False
            self._promoted = self._saved = None  # another project's revisions
            try:
                self.scan_master = (
                    None if current is None else manager.selected_scan_master_revision()
                )
            except Exception:  # unreadable Scan Master: Fit stays disabled
                self.scan_master = None
            self._sync_buttons()
        elif current is not None:
            # Selection changed in place (Edit > Undo/Redo): fit against the selected one.
            try:
                selected_id = manager.selected_scan_master_revision_id()
                if selected_id != getattr(self.scan_master, "revision_id", None):
                    self.scan_master = (
                        None if selected_id is None else manager.selected_scan_master_revision()
                    )
            except Exception:
                self.scan_master = None
            self._sync_buttons()
        unreadable: Exception | None = None
        try:
            selected = None if current is None else manager.selected_design_model()
        except Exception as error:
            selected, unreadable = None, error
        kind = (
            "unreadable"
            if unreadable is not None
            else None
            if selected is None
            else "fitted"
            if selected[0].get("scan_master_revision_id")
            else "standalone"
        )
        if self._project_design_kind != kind:
            self._project_design_kind = kind
            self._sync_buttons()  # the closure hint depends on it
        if current is None:
            self.project_design.setText("Project Design Model: no project open.")
            return
        if unreadable is not None:
            self.project_design.setText(f"Project Design Model unreadable: {unreadable}")
            return
        if selected is None:
            self.project_design.setText("Project Design Model: none saved yet.")
            return
        record, _document = selected
        size = record.get("overall_dimensions_mm_unverified") or {}
        width, depth = size.get("width"), size.get("depth")
        section = (
            f"W {float(width):.2f} × D {float(depth):.2f} "
            if width is not None and depth is not None and width != depth
            else f"Ø {float(size.get('diameter', 0)):.2f} "
        )
        references = "".join(
            f"\nSTEP reference: {item.get('file_name')}, "
            + " × ".join(f"{float(value):.2f}" for value in item.get("size_mm", ()))
            + " mm as declared by the file (not measured by PackLab; no mould or "
            "manufacturing use)"
            for item in manager.step_references()
            if item.get("design_model_revision_id") == record["revision_id"]
        )
        weighing = manager.interior_weighing()
        if (
            weighing is not None
            and weighing.get("design_model_revision_id") == record["revision_id"]
        ):
            try:
                references += "\n" + _weighing_text(weighing)
            except (KeyError, TypeError, ValueError):
                references += "\n" + tr("Interior from weighing: the stored result is unreadable.")
        neck = manager.neck_finish()
        if neck is not None and neck.get("design_model_revision_id") == record["revision_id"]:
            try:
                references += "\n" + _neck_text(neck)
            except (KeyError, IndexError, TypeError, ValueError):
                references += "\n" + tr("Neck finish: the stored result is unreadable.")
        self.project_design.setText(
            f"Project Design Model (current): {record['revision_id'][:34]}… "
            f"H {float(size.get('height', 0)):.2f} × {section}"
            + (
                f"mm_unverified; fitted to {str(record.get('scan_master_revision_id'))[:24]}…; "
                if record.get("scan_master_revision_id")
                else "mm_unverified; standalone design geometry (no Scan Master); "
            )
            + f"saved at project revision {record.get('project_revision')}"
            + references
        )

    def draft(self) -> dict[str, object] | None:
        """Unsaved editor state for autosave/crash recovery (re-fit + dimensions)."""

        if self.design is None:
            return None
        return {
            "contract": "packlab.studio-design-draft.v1",
            "scan_master_revision_id": self.design.model.fitted_to_scan_master_revision_id,
            "base_design_model_revision_id": self.design.model.revision_id,
            "height_mm": self.height_mm.value(),
            "diameter_mm": self.diameter_mm.value(),
            "depth_mm": self.depth_mm.value(),
        }

    @property
    def busy(self) -> bool:
        """A step or a fit is being worked out; a new one is refused until it is done."""
        return self._step is not None or self._fit_job is not None

    def restore_draft(self, draft: dict[str, Any]) -> bool:
        """Re-fit the draft's Scan Master and apply the draft's dimensions. The fit takes
        8-14 s on a real bottle, so it runs on a worker thread; True: restored (in place)
        or started (the result follows)."""
        label, manager = "Recover draft", self.project_manager
        try:
            if draft.get("contract") != "packlab.studio-design-draft.v1":
                raise md.MeasureDesignError("autosaved draft has an unknown format")
            scan_master = manager.selected_scan_master_revision()
            if scan_master is None or scan_master.revision_id != draft.get(
                "scan_master_revision_id"
            ):
                raise md.MeasureDesignError("the draft's Scan Master is no longer selected")
            height = float(draft["height_mm"])
            width = float(draft["diameter_mm"])
            depth = float(draft.get("depth_mm", draft["diameter_mm"]))
        except Exception as error:  # owner-facing: every refusal is shown, not raised
            self.status.setText(f"{label} failed: {error}")
            return False
        actor = self.actor.text().strip() or "owner"
        self.scan_master = scan_master
        revision_id = scan_master.revision_id

        def work() -> md.DesignState | pf.FamilyDesign:
            fitted = md.fit_design_automatically(scan_master, actor_id=actor)[0]
            return _edited(fitted, height, width, depth, actor)

        def done(restored: md.DesignState | pf.FamilyDesign) -> str:
            if getattr(self.scan_master, "revision_id", None) != revision_id:
                raise md.MeasureDesignError(
                    "the Scan Master changed while the draft was being restored"
                )
            self._adopt(restored)
            assert self.design is not None
            return f"restored autosaved draft {_size_text(self.design)} (not saved yet)"

        return self._background(label, "working out the shape of the autosaved draft", work, done)

    def _last_model_key(self) -> str:
        return f"measure/last_model/{self._project_id()}"

    def last_model(self) -> Path | None:
        value = self.settings.value(self._last_model_key())
        return Path(str(value)) if value and Path(str(value)).is_file() else None

    def offer_build(self, path: Path | None = None) -> bool:
        """Offer ``path`` (or the project's newest build) without replacing the open model."""
        layout = getattr(self.project_manager, "layout", None)
        if path is None and layout is not None:
            path = md.latest_built_model(layout.root)
        if path is None or (self.model is not None and self.model.path == Path(path)):
            return False
        self.offered_build = Path(path)
        self.newer_button.setToolTip(str(path))
        self.newer_button.show()
        self.status.setText(
            tr("A newer build is available: {name}. Your open model is kept.").format(
                name=Path(path).name
            )
        )
        return True

    def load_offered(self) -> bool:
        path = self.offered_build
        return path is not None and self.load(path)  # a raw build, not the Scene part

    def reload_last(self) -> bool:
        """Load the last model again (resets isolate/scale/fit like a fresh open)."""
        path = self.last_model()
        if path is None:
            self.status.setText(tr("No model loaded yet in this project."))
            return False
        return self.load(path)

    def _sync_buttons(self) -> None:
        last = self.last_model()
        self.reload_button.setEnabled(last is not None)
        self.reload_button.setText(
            tr("Reload last model") if last is None else f"{tr('Reload last model')}: {last.name}"
        )
        self.reload_button.setToolTip("" if last is None else str(last))
        self.isolate_button.setEnabled(self.model is not None)
        scaled_ready = self.isolation is not None
        self.marker_button.setEnabled(
            scaled_ready and bool(self.cameras) and self.workspace is not None
        )
        self.manual_button.setEnabled(scaled_ready)
        self.measure_button.setEnabled(self.frame is not None)
        self.report_button.setEnabled(self.measurements is not None)
        self.promote_button.setEnabled(self.frame is not None)
        # Fit is never a dead end: it promotes the measured part itself, and without
        # anything to fit it says what is missing.
        for widget in (self.height_mm, self.diameter_mm, self.apply_button, self.save_button):
            widget.setEnabled(self.design is not None)
        self.depth_mm.setEnabled(isinstance(self.design, pf.FamilyDesign))
        self.closure_button.setEnabled(isinstance(self.design, md.DesignState))
        # A disabled button says why, so the owner never meets a dead control.
        saved = self._project_design_kind
        if self.design is None and saved == "fitted":
            reason = tr(
                "The project's saved Design Model is not open in this editor. "
                "4. Fit Design Model makes a new automatic fit from the Scan Master and saves "
                "it as a new revision; edits of the saved one are not carried over."
            )
        elif self.design is None and saved == "standalone":
            reason = tr(
                "The project's saved Design Model is a standalone design (no Scan Master): "
                "edit it on Package Families."
            )
        elif self.design is None and saved == "unreadable":
            reason = tr("The project's saved Design Model cannot be read (see above).")
        elif self.design is None:
            reason = tr("No Design Model yet: fit one first (4. Fit Design Model).")
        elif not isinstance(self.design, md.DesignState):
            reason = tr(
                "Only available for round (revolved) bodies; this Design Model is non-round "
                "(lofted). Fit a round Design Model first."
            )
        else:
            reason = ""
        self.closure_button.setToolTip(reason)
        self.closure_button.setAccessibleDescription(reason)
        self.closure_hint.setText(reason)
        self.closure_hint.setVisible(bool(reason))
        fitting = self._fit_job is not None or self._step is not None
        self.fit_button.setEnabled(not fitting)
        self.step_button.setEnabled(True)  # refuses with a reason when nothing is saved
        self.weighing_button.setEnabled(True)  # likewise
        self.neck_button.setEnabled(True)  # likewise
        if fitting:  # nothing may change what is being fitted, or save over it, meanwhile
            for widget in (
                self.isolate_button,
                self.marker_button,
                self.manual_button,
                self.measure_button,
                self.promote_button,
                self.apply_button,
                self.save_button,
                self.closure_button,
                self.step_button,
                self.weighing_button,
                self.neck_button,
                self.height_mm,
                self.diameter_mm,
                self.depth_mm,
            ):
                widget.setEnabled(False)

    def _run(self, label: str, action: Callable[[], str]) -> bool:
        QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            # ponytail: runs on the UI thread (marker scale ~10 s on 24 photos); move to
            # JobManager when the Build-model job service lands.
            self.status.setText(f"{label}: {action()}")
            return True
        except Exception as error:  # owner-facing: every core refusal is shown, not raised
            self.status.setText(f"{label} failed: {error}")
            return False
        finally:
            QGuiApplication.restoreOverrideCursor()
            self._sync_buttons()

    def _background(
        self, label: str, doing: str, work: Callable[[], Any], done: Callable[[Any], str]
    ) -> bool:
        """``work`` on a worker thread (no widgets, changes nothing the page shows), then
        ``done(result)`` here on the UI thread; its text is the status, like ``_run``.
        True: done (in place) or started (the result follows)."""
        if not self.background:
            return self._run(label, lambda: done(work()))
        if self._step is not None or self._fit_job is not None:
            self.status.setText(f"{label}: still working on the last press")
            return False
        token = object()
        self._step = (token, label, done, self._project_id(), self.model)
        self.status.setText(
            f"{label}: {doing}… the window stays usable; the other steps wait until this is done"
        )
        self._sync_buttons()

        def run() -> None:
            try:
                result: object = work()
            except Exception as error:  # shown on the UI thread, never lost on the worker
                result = error
            try:
                self._step_done.emit(token, result)
            except RuntimeError:
                pass  # the view was closed meanwhile

        try:
            threading.Thread(target=run, name="packlab-measure-step", daemon=True).start()
        except Exception as error:  # no thread to be had: never leave the steps locked
            self._step = None
            self.status.setText(f"{label} failed: could not start the work ({error})")
            self._sync_buttons()
            return False
        return True

    def _step_finished(self, token: object, result: object) -> None:
        step = self._step
        if step is None or step[0] is not token:
            return  # a stale worker (the view moved on)
        _token, label, done, project_id, model = step
        self._step = None
        if self._project_id() != project_id or self.model is not model:
            # Another project was opened meanwhile: this result is for something no longer
            # on screen and must not be measured, promoted or saved under it.
            self.status.setText(
                f"{label}: not used - the project changed while this was being worked out. "
                "Press the button again."
            )
        elif isinstance(result, Exception):
            self.status.setText(f"{label} failed: {result}")
        else:
            self._run(label, lambda: done(result))
        self._sync_buttons()

    def _show(self, service: ViewportService) -> None:
        self.viewer.service = service
        self.viewer.fit()
        self.viewer.status.setText(
            "Drag to orbit, right-drag to pan, wheel to zoom. "
            "Units: mm_unverified after scale, reconstruction units before."
        )

    def _project_id(self) -> str:
        current = getattr(self.project_manager, "current", None)
        return current.project_id if current is not None else str(uuid.UUID(int=0))

    # ------------------------------------------------------------ steps

    def open_model(self) -> None:
        chosen = self._choose_file(self)
        if chosen:
            self.load(Path(chosen))

    def attach_step_reference(self) -> bool:
        """Keep an external STEP file with the current Design Model (PL-0498).

        Read and copied into the project on a worker thread (about 1 s per MB); the record is
        what the file declares, never a measurement or mould/manufacturing authority.
        """
        label, manager = tr("Attach STEP reference"), self.project_manager
        if getattr(manager, "current", None) is None:
            self.status.setText(f"{label}: {tr('open a project first')}")
            return False
        try:
            selected = manager.selected_design_model()
        except Exception as error:
            self.status.setText(f"{label} failed: {error}")
            return False
        if selected is None:
            self.status.setText(f"{label}: {tr('save a Design Model revision first')}")
            return False
        revision_id = selected[0]["revision_id"]
        chosen = self._choose_step(self)
        if not chosen:
            return False
        source = Path(chosen)

        def work() -> dict[str, Any]:
            from packlab_core.cad_step_import import import_step_reference

            reference = import_step_reference(source)
            relative = manager.store_step_file(source, reference.file_sha256)
            return {
                **reference.as_dict(),
                "artifact_path": relative,
                "design_model_revision_id": revision_id,
            }

        def done(record: dict[str, Any]) -> str:
            manager.record_step_reference(record)
            self.refresh_project_design()
            size = " × ".join(f"{value:.2f}" for value in record["size_mm"])
            return tr(
                "{name} kept with the Design Model; {size} mm as declared by the file "
                "(not measured by PackLab)"
            ).format(name=record["file_name"], size=size)

        return self._background(label, tr("reading the STEP file"), work, done)

    def interior_from_weighing(self) -> bool:
        """Derive the interior from the owner's two weighings (PL-0488).

        The Body's Design Model when one is linked, else the project's current one: its exact
        solid gives the outer volume, surface and mouth disc; computed on a worker thread.
        """
        label, manager = tr("Interior from weighing"), self.project_manager
        if getattr(manager, "current", None) is None:
            self.status.setText(f"{label}: {tr('open a project first')}")
            return False
        try:
            body = manager.part_design_model("body")
            selected = body or manager.selected_design_model()
        except Exception as error:
            self.status.setText(f"{label} failed: {error}")
            return False
        if selected is None:
            self.status.setText(f"{label}: {tr('save a Design Model revision first')}")
            return False
        record, document = selected
        revision_id = str(record["revision_id"])
        source = "body_part" if body is not None else "selected_design_model"
        inputs = self._ask_weighing(self)
        if not inputs:
            return False

        def work() -> dict[str, Any]:
            from packlab_core.cad_adapter import (
                cad_shape_geometry_digest,
                cad_shape_top_cap_area,
                cad_shape_volume_and_area,
            )
            from packlab_core.interior_from_weighing import interior_from_weighing

            from .design_workbench import load_design_model_session

            session = load_design_model_session(json.dumps(document).encode("utf-8"))
            handle = session.representation.shape_handle
            volume, area = cad_shape_volume_and_area(handle)
            mouth = cad_shape_top_cap_area(handle)
            result = interior_from_weighing(
                outer_volume_mm3=volume,
                outer_area_mm2=area,
                opening_area_mm2=mouth,
                **inputs,
            )
            if mouth == 0:
                result = replace(
                    result,
                    warnings=(
                        *result.warnings,
                        "the Design Model has no flat top closing the mouth, so the mouth "
                        "counts as wall and the mean wall reads thin",
                    ),
                )
            return result.as_dict(
                design_model_revision_id=revision_id,
                design_model_source=source,
                outer_geometry_sha256=cad_shape_geometry_digest(handle),
            )

        def done(result: dict[str, Any]) -> str:
            manager.record_interior_weighing(result)
            self.refresh_project_design()
            return _weighing_text(result)

        return self._background(label, tr("computing the interior"), work, done)

    def neck_finish_match(self) -> bool:
        """Match the saved Design Model's neck against the owner's finishes (PL-0488 b).

        The Body's Design Model when one is linked, else the project's current one; its
        revolved profile gives T and H (no standard table is embedded). Computed on a worker
        thread; the catalogue is kept per user in the settings as soon as its rows are valid,
        even when the match is then refused, so the owner never types it twice."""
        label, manager = tr("Neck finish"), self.project_manager
        if getattr(manager, "current", None) is None:
            self.status.setText(f"{label}: {tr('open a project first')}")
            return False
        try:
            body = manager.part_design_model("body")
            selected = body or manager.selected_design_model()
        except Exception as error:
            self.status.setText(f"{label} failed: {error}")
            return False
        if selected is None:
            self.status.setText(f"{label}: {tr('save a Design Model revision first')}")
            return False
        record, document = selected
        revision_id = str(record["revision_id"])
        source = "body_part" if body is not None else "selected_design_model"
        try:
            stored = json.loads(str(self.settings.value(NECK_CATALOGUE_SETTING, "[]") or "[]"))
        except ValueError:
            stored = []
        rows = self._ask_neck_catalogue(
            self,
            [item for item in stored if isinstance(item, dict)] if isinstance(stored, list) else [],
        )
        if rows is None:
            return False
        try:
            finishes = _neck_catalogue(rows)
        except ValueError as error:
            self.status.setText(f"{label} failed: {error}")
            return False
        self.settings.setValue(
            NECK_CATALOGUE_SETTING,
            json.dumps(
                [
                    {
                        "name": item.name,
                        "t_diameter_mm": item.t_diameter_mm,
                        "h_height_mm": item.h_height_mm,
                        "source": item.source,
                    }
                    for item in finishes
                ]
            ),
        )

        def work() -> dict[str, Any]:
            from packlab_core.neck_finish_match import (
                NeckFinishMatchError,
                match_neck_finish,
                neck_envelope,
            )

            from .design_workbench import load_design_model_session

            session = load_design_model_session(json.dumps(document).encode("utf-8"))
            profile = session.profile
            if profile is None:
                raise NeckFinishMatchError(
                    "profile_not_revolved",
                    "the Design Model is an oval or flat section loft with no round neck profile",
                )
            start, end = profile.domain
            count = max(2, int((end - start) / 0.5) + 1)  # every 0.5 mm, both ends included
            samples = (
                profile.evaluate(start + (end - start) * i / (count - 1)) for i in range(count)
            )
            envelope = neck_envelope(
                [(sample.axial, sample.radius) for sample in samples],
                scale_state=session.model.scale_state,
            )
            return match_neck_finish(envelope, finishes).as_dict(
                design_model_revision_id=revision_id, design_model_source=source
            )

        def done(result: dict[str, Any]) -> str:
            manager.record_neck_finish(result)
            self.refresh_project_design()
            return _neck_text(result)

        return self._background(label, tr("matching the neck"), work, done)

    def show_part(self, label: str | None, has_cloud: bool = True) -> None:
        """Name the selected project part on the load button (None: latest build)."""
        self.part_label = label
        if label is None:
            text = tr("Use latest project build")
        elif has_cloud:
            text = tr("Use selected part: {part}").format(part=label)
        else:
            text = tr("{part}: no scan yet").format(part=label)
        self.latest_button.setText(text)
        self.latest_button.setEnabled(label is None or has_cloud)

    def use_latest_build(self, path: Path | None = None) -> bool:
        """Load ``path`` (a just-finished build) or the newest build in the open project."""

        layout = getattr(self.project_manager, "layout", None)
        part = None
        if path is None and self.part_label is not None and self.part_provider is not None:
            path = self.part_provider()
            if path is None:  # never fall back to another build behind the owner's back
                self.status.setText(tr("{part}: no scan yet").format(part=self.part_label))
                return False
            part = self.part_key if self.part_key in ("closure", "body") else None
        if path is None and layout is not None:
            path = md.latest_built_model(layout.root)
        if path is None:
            self.status.setText("No built model in this project yet: run Build model first.")
            return False
        if self.model is not None and self.model.path == Path(path):
            self.loaded_part = part
            return True
        return self.load(Path(path), part=part)

    def load(self, path: Path, *, part: str | None = None) -> bool:
        """Open ``path``; ``part``: the Scene part it is, whose Design Model its fit becomes
        (PL-0487). The file is read on a worker thread; True means opened or opening."""

        def work() -> tuple[Any, ...]:
            model = md.load_model(path)
            workspace = md.find_colmap_workspace(path)
            cameras = md.read_colmap_cameras(workspace[1]) if workspace else ()
            stride = max(1, len(model.points) // POINT_DISPLAY_BUDGET)
            shown = model.points[::stride]
            geometry = PointCloudGeometry(
                tuple(map(tuple, shown.tolist())),
                _colors(None if model.colors is None else model.colors[::stride], len(shown)),
            )
            return model, workspace, cameras, geometry

        def done(result: tuple[Any, ...]) -> str:
            self.model, self.workspace, self.cameras, geometry = result
            assert self.model is not None
            companion = md.companion_mesh_path(path) if self.model.triangles is None else None
            self.part_record = self._combined_part(path)
            if self.part_record is not None:
                companion = self._part_mesh(self.part_record)
            self.mesh_model = self.model if self.model.triangles is not None else None
            self._companion = companion
            self.isolation = self.scale = self.frame = self.measurements = None
            self.scan_master = self.design = None
            self._promoted = self._saved = None
            current = getattr(self.project_manager, "current", None)
            self._model_project = None if current is None else current.project_id
            self.loaded_part = part
            service = ViewportService(self.viewer.service.adapter)
            service.add_geometry("model", SceneObjectKind.SCAN_MESH, geometry)
            self._show(service)
            kind = "mesh" if self.model.triangles is not None else "point cloud"
            cams = (
                f"{len(self.cameras)} COLMAP cameras" if self.cameras else "no camera poses found"
            )
            bleed = (
                f" {self.model.free_space_removed:,} silhouette-bleed points left out "
                f"({self.model.free_space_method})."
                if self.model.free_space_removed
                else ""
            )
            self.results.setText(
                f"{path.name}: {len(self.model.points):,}-point {kind}, {cams}.{bleed} "
                "Units: reconstruction units until scale is set."
            )
            self.settings.setValue(self._last_model_key(), str(path))
            self.offered_build = None
            self.newer_button.hide()
            return "loaded"

        # ``loaded_part`` stays what it is until the new model is on screen: until then
        # (and when the file cannot be read) the open model is still that part.
        return self._background("Open", f"reading {path.name}", work, done)

    def _combined_part(self, path: Path) -> dict[str, Any] | None:
        """The project's Combine-part record whose merged cloud is ``path`` (PL-0485)."""
        manager, layout = self.project_manager, getattr(self.project_manager, "layout", None)
        if layout is None or not hasattr(manager, "part_merges"):
            return None
        for record in manager.part_merges().values():
            artifact = record.get("artifact_path")
            if record.get("status") == "combined" and isinstance(artifact, str):
                if os.path.normcase(str(layout.root / artifact)) == os.path.normcase(str(path)):
                    return record
        return None

    def _part_mesh(self, record: dict[str, Any]) -> Path | None:
        layout = self.project_manager.layout
        artifact = record.get("mesh_artifact_path")
        if not isinstance(artifact, str):
            return None
        mesh = layout.path("derived", artifact.removeprefix("derived/"))
        if not mesh.is_file():
            raise md.MeasureDesignError(
                "the part surface mesh is missing or changed; combine again"
            )
        return mesh

    def isolate(self) -> None:
        model = self.model
        if model is None:
            return

        record, cameras, project_id = self.part_record, self.cameras, self._project_id()

        def work() -> tuple[md.Isolation, PointCloudGeometry, _Scaled | None]:
            isolation = (
                md.isolate_object(model, cameras)
                if record is None
                else md.isolate_in_mat_frame(model)
            )
            upright = md.upright_matrix(isolation)
            points = model.points[isolation.object_indices] @ upright[:3, :3].T + upright[:3, 3]
            colors = None if model.colors is None else model.colors[isolation.object_indices]
            geometry = PointCloudGeometry(_display(points), _colors(colors, len(points)))
            # A combined part is already in mm: its scale comes from its source builds.
            scaled = (
                None
                if record is None
                else _scaled(model, isolation, md.part_combine_scale(model, record), project_id)
            )
            return isolation, geometry, scaled

        def done(result: tuple[md.Isolation, PointCloudGeometry, _Scaled | None]) -> str:
            self.isolation, geometry, scaled = result
            isolation = self.isolation
            self.scale = self.frame = self.measurements = None
            service = ViewportService(self.viewer.service.adapter)
            service.add_geometry("object", SceneObjectKind.SCAN_MESH, geometry)
            self._show(service)
            bottom = isolation.center
            top = isolation.center + isolation.normal * isolation.top
            self.point_a.setText(", ".join(f"{value:.6g}" for value in bottom))
            self.point_b.setText(", ".join(f"{value:.6g}" for value in top))
            self.results.setText(
                f"Object only: {len(isolation.object_indices):,} points kept of "
                f"{len(model.points):,}. Method {isolation.method}: "
                + "; ".join(isolation.notes)
                + ". Manual points prefilled with the object's base and top along its axis."
            )
            if record is not None and scaled is not None:
                note = self.results.text()
                self._show_scaled(scaled)
                badge = (
                    "\ncombined on the scan roles, UNVERIFIED "
                    f"({len(record.get('disagreements') or [])} differences): "
                    "OWNER_CONFIRMED_UNVERIFIED, this part was combined because the owner gave "
                    "both scans to it, although its scans disagree; a Scan Master or Design Model "
                    "built from it stays unverified."
                    if record.get("verification") == "OWNER_CONFIRMED_UNVERIFIED"
                    else ""
                )
                self.results.setText(f"{note}\n{self.results.text()}{badge}")
            return "isolated"

        self._background("Isolate", "separating the object from the mat", work, done)

    def _set_scale(self, scale: md.ScaleResult) -> str:
        assert self.model is not None and self.isolation is not None
        return self._show_scaled(_scaled(self.model, self.isolation, scale, self._project_id()))

    def _show_scaled(self, scaled: _Scaled) -> str:
        """Adopt a worked-out scale: the object upright, in mm, on screen."""
        scale, self.frame, geometry = scaled
        self.scale = scale
        self.measurements = None
        service = ViewportService(self.viewer.service.adapter)
        service.add_geometry("object", SceneObjectKind.SCAN_MESH, geometry)
        self._show(service)
        relative = 100 * scale.uncertainty / scale.mm_per_unit
        self.results.setText(
            f"Scale source: {scale.source} — {scale.mm_per_unit:.4g} mm per unit "
            f"(± {relative:.2g} %), {scale.details}. Upright: base-plane normal is +Z. "
            "State METRIC_UNVERIFIED (no physical validation)."
        )
        return scale.source

    def scale_from_markers(self) -> None:
        model, isolation, workspace = self.model, self.isolation, self.workspace
        if model is None or isolation is None or workspace is None:
            return

        # Everything the worker needs is read from the page here, on the UI thread.
        cameras, project_id = self.cameras, self._project_id()
        correction = self.bar_mm.value() / md.MAT_REFERENCE_BAR_MM

        def work() -> _Scaled:
            revision = "camera-" + md._sha256_file(workspace[1] / "images.bin")[:40]
            scale = md.estimate_marker_scale(
                model, isolation, cameras, workspace[0], revision, print_correction=correction
            )
            return _scaled(model, isolation, scale, project_id)

        self._background(
            "Marker scale",
            f"reading the mat markers in {len(cameras)} photos (this can take a minute)",
            work,
            self._show_scaled,
        )

    def scale_manually(self) -> None:
        model = self.model
        if model is None or self.isolation is None:
            return

        def parse(text: str) -> tuple[float, float, float]:
            values = [float(item) for item in re.split(r"[,\s]+", text.strip()) if item]
            if len(values) != 3:
                raise md.MeasureDesignError("points need three numbers: x, y, z")
            return values[0], values[1], values[2]

        self._run(
            "Manual scale",
            lambda: self._set_scale(
                md.manual_scale(
                    model,
                    parse(self.point_a.text()),
                    parse(self.point_b.text()),
                    self.known_mm.value(),
                )
            ),
        )

    def measure(self) -> None:
        frame, model, isolation = self.frame, self.model, self.isolation
        if frame is None or model is None or isolation is None:
            return

        def action() -> str:
            self.measurements = result = md.measure(frame, model, isolation)
            lines = [f"{item.name.replace('_', ' ')}: {item.display}" for item in result.dimensions]
            lines.append(
                f"bounding box W×D×H: {result.bounding.width:.1f} × {result.bounding.depth:.1f} × "
                f"{result.bounding.height:.1f} mm_unverified"
            )
            lines.extend(result.notes)
            lines.append(f"scale source: {frame.scale.source}; METRIC_UNVERIFIED")
            self.results.setText("\n".join(lines))
            return "measured"

        self._run("Measure", action)

    def save_printable_mat(self) -> None:
        """PL-0501: the versioned printable target; nominal geometry, never a physical check."""

        chosen = self._choose_mat_save(self, "packlab-a4-calibration-mat.svg")
        if not chosen:
            return
        target = Path(chosen)
        if target.suffix.lower() != ".svg":
            target = target.with_name(target.name + ".svg")

        def action() -> str:
            target.write_bytes(mat_svg_path("a4").read_bytes())
            return (
                f"wrote {target.name}: print at 100 % (actual size, no fit to page), "
                "then measure the 100 mm bar with a ruler and enter it below"
            )

        self._run("Printable mat", action)

    def export_report(self) -> None:
        if self.measurements is None or self.frame is None:
            return
        target = self._choose_save(self, "dimension-report.json")
        if not target:
            return
        measurements, frame = self.measurements, self.frame

        def action() -> str:
            current = getattr(self.project_manager, "current", None)
            report = md.dimension_report(
                measurements,
                frame,
                project_id=self._project_id(),
                project_revision=f"r{current.revision}" if current is not None else "r0",
            )
            json_path, markdown_path = md.write_dimension_report(report, Path(target))
            return f"wrote {json_path.name} and {markdown_path.name}"

        self._run("Report", action)

    def promotion_request(self, actor_id: str, reason: str) -> ScanMasterPromotionRequest | None:
        """Shell ``scan_master_request_provider``: the cleaned object selection."""

        if self.model is None or self.isolation is None or self.frame is None:
            return None
        if self._step is not None:  # the model, its isolation or its scale is being replaced
            raise md.MeasureDesignError("still working on the last step; promote when it is done")
        request, self.mesh_model, self.frame = self._promotion_work(actor_id, reason)()
        return request

    def _promotion_work(
        self, actor_id: str, reason: str
    ) -> Callable[[], tuple[ScanMasterPromotionRequest, md.LoadedModel, md.Frame]]:
        """The slow part of a promotion as a function that touches no widget and changes
        nothing here: read the surface mesh if needed, clean the object, build the request.
        Returns (request, mesh model, frame); the caller adopts the last two."""
        model, isolation, frame = self.model, self.isolation, self.frame
        assert model is not None and isolation is not None and frame is not None
        mesh_model, companion, record = self.mesh_model, self._companion, self.part_record
        project_id = self._project_id()

        def work() -> tuple[ScanMasterPromotionRequest, md.LoadedModel, md.Frame]:
            mesh, measured = mesh_model, frame
            if mesh is None:
                if companion is None:
                    raise md.MeasureDesignError(
                        "promotion needs a mesh; open the built OBJ/PLY mesh"
                    )
                mesh = md.load_model(companion)
                if record is not None and mesh.sha256 != record.get("mesh_sha256"):
                    raise md.MeasureDesignError(
                        "the part surface mesh changed on disk; combine the part again"
                    )
            if measured.geometry.project_id != project_id:
                measured = md.build_frame(model, isolation, measured.scale, project_id=project_id)
            request = md.promotion_request(
                project_id=project_id,
                model=model,
                mesh_model=mesh,
                isolation=isolation,
                frame=measured,
                actor_id=actor_id,
                reason=reason,
                part_record=record,
            )
            return request, mesh, measured

        return work

    def promote(self) -> None:
        manager = self.project_manager
        if manager is None or getattr(manager, "current", None) is None:
            self.status.setText("Promote: open or create a project first (File menu).")
            return

        if self._frame_is_selected_scan_master():
            self.status.setText("Promote: this measurement is already the Scan Master.")
            return
        if self.model is None or self.isolation is None or self.frame is None:
            self.status.setText("Promote failed: isolate and scale the object first")
            return
        if self._step is not None:  # the model, its isolation or its scale is being replaced
            self.status.setText(
                "Promote failed: still working on the last step; promote when it is done"
            )
            return
        frame = self.frame
        work = self._promotion_work(self.actor.text().strip(), self.reason.text().strip())

        def done(
            result: tuple[ScanMasterPromotionRequest, md.LoadedModel, md.Frame],
        ) -> str:
            if self.frame is not frame:  # measured again meanwhile: not this measurement's
                raise md.MeasureDesignError(
                    "the measurement changed while the Scan Master was being prepared; "
                    "press Promote again"
                )
            request, self.mesh_model, self.frame = result
            return self._commit_promotion(request)

        self._background("Promote", "preparing the Scan Master", work, done)

    def _frame_is_selected_scan_master(self) -> bool:
        """True while the measured frame's own promotion is the project's selected one."""
        manager = self.project_manager
        if self._promoted is None or self._promoted[0] is not self.frame:
            return False
        if getattr(manager, "current", None) is None:
            return False
        return bool(manager.selected_scan_master_revision_id() == self._promoted[1])

    def _promote(self) -> str:
        manager = self.project_manager
        if manager is None or getattr(manager, "current", None) is None:
            raise md.MeasureDesignError("open or create a project first (File menu)")
        request = self.promotion_request(self.actor.text().strip(), self.reason.text().strip())
        if request is None:
            raise md.MeasureDesignError("isolate and scale the object first")
        return self._commit_promotion(request)

    def _commit_promotion(self, request: ScanMasterPromotionRequest) -> str:
        """Persist and select a prepared promotion (UI thread: it changes the project)."""
        manager = self.project_manager
        if manager is None or getattr(manager, "current", None) is None:
            raise md.MeasureDesignError("open or create a project first (File menu)")
        assert self.model is not None and self.frame is not None
        # PL-0487: the cloud -> Scan Master (= Design Model) frame, so placed parts can be
        # composed into Design Model frames later.
        source_frame = {
            "source_cloud_sha256": self.model.sha256,
            "source_frame": (
                "part_combine_mat_frame_mm"
                if self.part_record is not None
                else "reconstruction_units"
            ),
            "part": self.loaded_part,
            "source_to_scan_master": [float(v) for v in self.frame.matrix.ravel()],
        }
        revision = ScanMasterPromotionAction(manager).promote(
            request,
            expected_project_revision=manager.current.revision,
            source_frame=source_frame,
        )
        self.scan_master = revision
        self._promoted = (self.frame, revision.revision_id)
        self.design = None  # a fit of the previous Scan Master is not this one's
        self._show_scan_master()
        return (
            f"Scan Master {revision.revision_id[:24]}… selected; "
            f"{len(revision.mesh.triangles):,} triangles; DEFERRED_OWNER_VALIDATION"
        )

    def _show_scan_master(self, design: MeshGeometry | None = None) -> None:
        service = ViewportService(self.viewer.service.adapter)
        points = None
        if self.measurements is not None:
            points = self.measurements.points_mm[
                :: max(1, len(self.measurements.points_mm) // POINT_DISPLAY_BUDGET)
            ]
        elif self.scan_master is not None:
            points = np.asarray(self.scan_master.mesh.vertices)
        if points is not None:
            if design is not None and isinstance(self.design, pf.FamilyDesign):
                # The section loft has its own frame (long side on X): show the scan in it.
                matrix = pf.scan_master_to_design_matrix(self.design.as_dict())
                points = np.asarray(points) @ matrix[:3, :3].T + matrix[:3, 3]
            service.add_geometry(
                "scan", SceneObjectKind.SCAN_MESH, PointCloudGeometry(_display(points))
            )
        if design is not None:
            service.add_geometry(_DESIGN_COLOR, SceneObjectKind.DESIGN_MODEL, design)
            service.select(_DESIGN_COLOR)
        self._show(service)

    def _design_geometry(self) -> MeshGeometry:
        design = self.design
        assert design is not None
        if isinstance(design, md.DesignState):
            mesh = design.preview_mesh()
        else:
            mesh = design.parts[0].preview.mesh
        return MeshGeometry(_display(np.asarray(mesh.vertices)), mesh.triangles)

    def _adopt(self, design: md.DesignState | pf.FamilyDesign) -> None:
        """Make ``design`` the edited model: spins, overlay, unsaved until saved."""
        self.design = design
        height, width, depth = _dims(design)
        self.height_mm.setValue(height)
        self.diameter_mm.setValue(width)
        self.depth_mm.setValue(depth)
        self._show_scan_master(self._design_geometry())
        self._mark_dirty()

    def _scan_master_for_fit(self) -> str:
        """Promote the measured part when it is not the Scan Master yet; else use the
        project's selected one. Returns a status prefix; raises when nothing can be fitted."""
        manager = self.project_manager
        current = getattr(manager, "current", None)
        if current is None:
            raise md.MeasureDesignError("open or create a project first (File menu)")
        if self.model is not None:
            # A model is on screen: only ever fit that model, never an older Scan Master.
            if self._model_project != current.project_id:
                raise md.MeasureDesignError(
                    "this model was opened in another project; open it again in this one"
                )
            if self.frame is None:
                raise md.MeasureDesignError(
                    "the loaded model is not measured yet: press 1. Isolate object and "
                    "2. Scale, then Fit again"
                )
            if self._promoted is None or self._promoted[0] is not self.frame:
                return self._promote() + ". "
            if not self._frame_is_selected_scan_master():
                raise md.MeasureDesignError(
                    "this measurement's Scan Master is no longer the selected one "
                    "(Edit > Undo changed it): use Edit > Redo, or press 2. Scale again"
                )
            if getattr(self.scan_master, "revision_id", None) != self._promoted[1]:
                self.scan_master = manager.selected_scan_master_revision()
            return ""
        self.scan_master = manager.selected_scan_master_revision()
        if self.scan_master is None:
            raise md.MeasureDesignError(
                "nothing to fit yet. Open the built model (or use the selected part), press "
                "1. Isolate object and 2. Scale; this button then promotes the Scan Master, "
                "detects the shape and builds the Design Model in one step"
            )
        return ""

    def _design_is_current(self) -> bool:
        """The shown design is saved, unedited, fitted to the Scan Master in use and still
        the project's current Design Model."""
        design, manager = self.design, self.project_manager
        if design is None or self._saved is None or self._saved[0] != design.model.revision_id:
            return False
        if design.model.fitted_to_scan_master_revision_id != getattr(
            self.scan_master, "revision_id", None
        ):
            return False
        selected = manager.selected_design_model()
        return selected is not None and selected[0]["revision_id"] == design.model.revision_id

    def fit_design(self) -> None:
        """Promote if needed (quick, here), then work out the shape on a worker thread: the
        section fit takes 8-14 s on a real bottle and must not freeze the window."""
        label = "Fit Design Model"
        if self._fit_job is not None or self._step is not None:
            self.status.setText(f"{label}: still working on the last press")
            return
        QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)  # promoting writes a mesh
        try:
            promoted = self._scan_master_for_fit()
            if self._design_is_current() and self.design is not None:
                self.status.setText(  # pressing Fit again must not pile up identical revisions
                    f"{label}: already fitted and saved: Design Model "
                    f"{self.design.model.revision_id[:26]}… ({_size_text(self.design)}) is the "
                    "project's current one"
                )
                return
        except Exception as error:  # owner-facing: every core refusal is shown, not raised
            self.status.setText(f"{label} failed: {error}")
            return
        finally:
            QGuiApplication.restoreOverrideCursor()
            self._sync_buttons()
        scan_master, actor = self.scan_master, self.actor.text().strip() or "owner"
        if not self.background_fit:
            self._run(
                label,
                lambda: self._fitted(
                    promoted, *md.fit_design_automatically(scan_master, actor_id=actor)
                ),
            )
            return
        current = getattr(self.project_manager, "current", None)
        job = (
            object(),
            scan_master.revision_id,
            None if current is None else current.project_id,
            self.loaded_part,
        )
        self._fit_job = job
        self.status.setText(
            f"{label}: {promoted}working out the shape… the window stays usable; the other "
            "steps wait until this is done"
        )
        self._sync_buttons()

        def work() -> None:
            try:
                result: object = md.fit_design_automatically(scan_master, actor_id=actor)
            except Exception as error:  # shown on the UI thread, never lost on the worker
                result = error
            try:
                self._fit_done.emit(job, promoted, result)
            except RuntimeError:
                pass  # the view was closed while fitting

        try:
            threading.Thread(target=work, name="packlab-fit-design", daemon=True).start()
        except Exception as error:  # no thread to be had: never leave the steps locked
            self._fit_job = None
            self.status.setText(f"{label} failed: could not start the work ({error})")
            self._sync_buttons()

    def _fit_finished(self, job: object, promoted: str, result: object) -> None:
        label = "Fit Design Model"
        if self._fit_job is None or job is not self._fit_job:
            return  # a stale worker (the view moved on)
        _token, revision_id, project_id, part = self._fit_job
        self._fit_job = None
        current = getattr(self.project_manager, "current", None)
        same_project = (None if current is None else current.project_id) == project_id
        if (
            not same_project
            or getattr(self.scan_master, "revision_id", None) != revision_id
            or self.loaded_part != part  # the save goes under the part on screen
        ):
            # Another project, part, model or Scan Master was chosen meanwhile: this result
            # is for something no longer on screen and must not be saved under it.
            self.status.setText(
                f"{label}: not used - the part or its Scan Master changed while the shape was "
                "being worked out. Press 4. Fit Design Model again."
            )
            self._sync_buttons()
            return
        if isinstance(result, Exception):
            self.status.setText(f"{label} failed: {result}")
            self._sync_buttons()
            return
        design, detected = cast("tuple[md.DesignState | pf.FamilyDesign, str]", result)
        self._run(label, lambda: self._fitted(promoted, design, detected))

    def _fitted(
        self, promoted: str, design: md.DesignState | pf.FamilyDesign, detected: str
    ) -> str:
        """Adopt and save a finished fit; returns the status text."""
        self._adopt(design)
        notes = "; ".join(design.notes) if isinstance(design, md.DesignState) else ""
        kind = (
            "revolved (round) model"
            if isinstance(design, md.DesignState)
            else "lofted section model"
        )
        manager = self.project_manager
        if getattr(manager, "current", None) is None:
            saved = "Not saved (no project open): Save Design Model revision writes a file."
        else:
            try:  # the fit itself stands even if the project refuses the write
                saved = (
                    self._save() + ". Labels > Use project Design Model opens it; Apply dimensions "
                    "then Save Design Model revision records an edit."
                )
            except Exception as error:
                saved = f"NOT saved automatically ({error}); press Save Design Model revision."
        return (
            f"{promoted}detected {detected} (software-detected, not owner-confirmed). "
            f"Design Model {design.model.revision_id[:26]}… fitted as a {kind} "
            f"({_size_text(design)})"
            + (f"; {notes}" if notes else "")
            + f". {saved} Overlay: yellow = Design Model, cyan = scan."
        )

    def apply_dimensions(self) -> bool:
        """New dimensions worked out on a worker thread (an oval loft takes ~0.5 s), then
        adopted here; a result for a Design Model that changed meanwhile is not used."""
        design = self.design
        if design is None:
            return False
        actor = self.actor.text().strip() or "owner"
        sizes = (self.height_mm.value(), self.diameter_mm.value(), self.depth_mm.value())

        def work() -> md.DesignState | pf.FamilyDesign:
            return _edited(design, *sizes, actor)

        def done(edited: md.DesignState | pf.FamilyDesign) -> str:
            if self.design is not design:
                raise md.MeasureDesignError(
                    "the Design Model changed while the new dimensions were worked out; "
                    "press Apply again"
                )
            self._adopt(edited)
            return (
                f"revision {edited.model.revision_id[:26]}… {_size_text(edited)}; "
                "Scan Master unchanged; not saved yet (Save Design Model revision)"
            )

        return self._background("Edit dimensions", "applying the dimensions", work, done)

    def open_closure_dialog(self) -> None:
        design = self.design
        if not isinstance(design, md.DesignState):
            return
        dialog = ClosureThreadDialog(
            design,
            self.actor.text().strip() or "owner",
            self._choose_directory,
            self,
            saved_revision=lambda: None if self._saved is None else self._saved[0],
        )
        dialog.attached.connect(self._closure_attached)
        self.closure_dialog = dialog
        dialog.open()

    def _closure_attached(self, design: md.DesignState) -> None:
        self._adopt(design)
        self.status.setText(
            tr("Neck finish / closure attached")
            + f": revision {design.model.revision_id[:26]}… "
            + tr("mm_unverified, not for mould use")
            + "; "
            + tr("not saved yet (Save Design Model revision)")
        )
        self._sync_buttons()

    def save_design(self) -> None:
        if self.design is not None:
            self._run("Save Design Model", self._save)

    def _save(self) -> str:
        design = self.design
        assert design is not None
        if self._saved is not None and self._saved[0] == design.model.revision_id:
            # Fit saved it; pressing Save again is not an error - but only claim it is the
            # project's current model while it still is (Edit > Undo may have moved on).
            if getattr(self.project_manager, "current", None) is None:
                return "already " + self._saved[1]  # file-only save, no project authority
            selected = self.project_manager.selected_design_model()
            if selected is not None and selected[0]["revision_id"] == design.model.revision_id:
                return "already " + self._saved[1]
            raise md.MeasureDesignError(
                "this revision was saved earlier but is no longer the project's current "
                "Design Model: Edit > Redo selects it again"
            )
        name = design.model.revision_id.split(":")[-1][:32] + ".json"
        manager = self.project_manager

        if getattr(manager, "current", None) is not None:
            # Project authority writes derived/design_model/<id>.json create-only and
            # selects it as the project's current Design Model (lineage: Scan Master).
            part = self.loaded_part
            record = manager.persist_design_model_revision(
                design.as_dict(),
                expected_revision=manager.current.revision,
                **({"part": part} if part else {}),
            )
            target = manager.layout.root / record["artifact_path"]
            note = "now the project's current Design Model"
            if part:
                note += tr(" and the {part} Design Model").format(part=tr(part.capitalize()))
        else:
            chosen = self._choose_save(self, f"design-model-{name}")
            if not chosen:
                return "cancelled"
            target = Path(chosen)
            with target.open("x", encoding="utf-8") as handle:  # append-only
                json.dump(design.as_dict(), handle, sort_keys=True, indent=1, default=str)
            note = "no project open: file only, not in project authority"
        self.saved_design_path = target
        self.dirty = False
        self.draft_saved.emit()
        self._saved = (design.model.revision_id, f"saved {target}; {note}")
        return self._saved[1]
