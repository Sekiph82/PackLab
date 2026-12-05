"""Shipping Case route (PL-0496): design a FEFCO 0201 case around a packed unit, see the
dieline, export it as SVG or DXF. All geometry comes from ``packlab_core.carton_case``.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QByteArray, QSize, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap, QResizeEvent
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from packlab_core.carton_case import (
    CartonCaseDesign,
    CartonCaseError,
    CartonCaseSpec,
    carton_dieline_dxf,
    carton_dieline_svg,
    design_carton_case,
)

from .i18n import tr
from .wrap_label import WrapLabel

DestinationProvider = Callable[[str, str], str | None]  # (suggested name, filter) -> path


class ShippingCaseView(QWidget):
    def __init__(self, destination_provider: DestinationProvider | None = None) -> None:
        super().__init__()
        self.setObjectName("packlab.route.shipping-case")
        self._destination = destination_provider or _ask_path
        self.design: CartonCaseDesign | None = None

        self.product_length = self._mm(62.0, "packlab.case.product-length")
        self.product_width = self._mm(62.0, "packlab.case.product-width")
        self.product_height = self._mm(173.0, "packlab.case.product-height")
        self.count_length = self._count(4, "packlab.case.count-length")
        self.count_width = self._count(3, "packlab.case.count-width")
        self.count_layers = self._count(1, "packlab.case.count-layers")
        self.clearance = self._mm(2.0, "packlab.case.clearance", minimum=0.0, maximum=50.0)
        self.caliper = self._mm(4.0, "packlab.case.caliper", minimum=0.5, maximum=20.0)
        self.glue_tab = self._mm(35.0, "packlab.case.glue-tab", minimum=1.5, maximum=100.0)
        self.grammage = self._mm(0.0, "packlab.case.grammage", minimum=0.0, maximum=5000.0)
        self.ect = self._mm(0.0, "packlab.case.ect", minimum=0.0, maximum=50.0)
        self.grammage.setSuffix(" g/m²")
        self.grammage.setSpecialValueText(tr("not declared"))
        self.ect.setSuffix(" kN/m")
        self.ect.setSpecialValueText(tr("not declared"))

        product = QGroupBox(tr("Packed unit (one product)"))
        product_form = QFormLayout(product)
        product_form.addRow(tr("Length"), self.product_length)
        product_form.addRow(tr("Width"), self.product_width)
        product_form.addRow(tr("Height"), self.product_height)
        layout_box = QGroupBox(tr("Units in the case"))
        layout_form = QFormLayout(layout_box)
        layout_form.addRow(tr("Along the length"), self.count_length)
        layout_form.addRow(tr("Along the width"), self.count_width)
        layout_form.addRow(tr("Layers"), self.count_layers)
        layout_form.addRow(tr("Total clearance"), self.clearance)
        board = QGroupBox(tr("Board (declared by the supplier)"))
        board_form = QFormLayout(board)
        board_form.addRow(tr("Caliper"), self.caliper)
        board_form.addRow(tr("Glue tab"), self.glue_tab)
        board_form.addRow(tr("Grammage"), self.grammage)
        board_form.addRow(tr("Edge crush (ECT)"), self.ect)

        self.summary = WrapLabel("")
        self.summary.setObjectName("packlab.case.summary")
        self.summary.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.preview = _DielinePreview()
        self.export_svg = QPushButton(tr("Export dieline (SVG)…"))
        self.export_svg.setObjectName("packlab.case.export-svg")
        self.export_dxf = QPushButton(tr("Export dieline (DXF)…"))
        self.export_dxf.setObjectName("packlab.case.export-dxf")
        self.export_svg.clicked.connect(lambda: self._export("svg"))
        self.export_dxf.clicked.connect(lambda: self._export("dxf"))
        self.status = WrapLabel("")
        self.status.setObjectName("packlab.case.status")

        inputs = QHBoxLayout()
        for box in (product, layout_box, board):
            inputs.addWidget(box)
        buttons = QHBoxLayout()
        buttons.addWidget(self.export_svg)
        buttons.addWidget(self.export_dxf)
        buttons.addStretch(1)
        body = QWidget()
        column = QVBoxLayout(body)
        note = WrapLabel(
            tr(
                "Regular slotted case (FEFCO 0201). Sizes are nominal design values from the "
                "inputs; only the board caliper is allowed for (flute direction, print side and "
                "scoring allowances are not modelled). The board supplier must confirm the die "
                "before manufacturing."
            )
        )
        column.addWidget(note)
        column.addLayout(inputs)
        column.addWidget(self.summary)
        column.addWidget(self.preview, 1)
        column.addLayout(buttons)
        column.addWidget(self.status)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(body)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)

        for spin in self._inputs():
            spin.valueChanged.connect(self.recompute)
        self.recompute()

    def _inputs(self) -> tuple[QDoubleSpinBox | QSpinBox, ...]:
        return (
            self.product_length, self.product_width, self.product_height, self.count_length, self.count_width,
            self.count_layers, self.clearance, self.caliper, self.glue_tab, self.grammage,
            self.ect,
        )  # fmt: skip

    def recompute(self) -> None:
        try:
            spec = CartonCaseSpec(
                product_length_mm=self.product_length.value(),
                product_width_mm=self.product_width.value(),
                product_height_mm=self.product_height.value(),
                count_length=self.count_length.value(),
                count_width=self.count_width.value(),
                count_layers=self.count_layers.value(),
                clearance_mm=self.clearance.value(),
                board_caliper_mm=self.caliper.value(),
                glue_tab_mm=self.glue_tab.value(),
                board_grammage_gsm=self.grammage.value() or None,
                edge_crush_kn_per_m=self.ect.value() or None,
            )
            self.design = design_carton_case(spec)
        except CartonCaseError as exc:
            self.design = None
            code = str(exc)
            self.summary.setText(tr("Cannot design this case: ") + tr(_REFUSALS.get(code, code)))
            self.preview.show_svg(None)
            self.status.setText("")
            self._set_export_enabled(False)
            return
        d = self.design
        lines = [
            tr("Units per case: ") + str(d.units_per_case),
            tr("Inside (L x W x D): ") + _mm3(d.inside_mm),
            tr("Outside (L x W x D): ") + _mm3(d.outside_mm),
            tr("Flat blank: ") + f"{d.blank_mm[0]:.1f} x {d.blank_mm[1]:.1f} mm, "
            f"{d.blank_area_m2:.4f} m²",
        ]
        if d.blank_mass_g is not None:
            lines.append(tr("Blank mass (declared grammage): ") + f"{d.blank_mass_g:.1f} g")
        if d.box_compression_n is not None:
            lines.append(
                tr("Compression estimate (McKee, not a test): ")
                + f"{d.box_compression_n:.0f} N (≈ {d.box_compression_n / 9.80665:.0f} kgf)"
            )
        lines.append(tr("Revision: ") + d.revision_id)
        self.summary.setText("\n".join(lines))
        self.preview.show_svg(carton_dieline_svg(d))
        self.status.setText("")  # an earlier "saved" line belongs to an earlier design
        self._set_export_enabled(True)

    def _export(self, kind: str) -> None:
        if self.design is None:
            return
        suffix = self.design.revision_id.split(":")[-1][:12]
        name = f"shipping-case-{suffix}.{kind}"
        path = self._destination(name, "SVG (*.svg)" if kind == "svg" else "DXF (*.dxf)")
        if not path:
            return
        if not path.lower().endswith("." + kind):
            path += "." + kind
        data = carton_dieline_svg(self.design) if kind == "svg" else carton_dieline_dxf(self.design)
        try:
            Path(path).write_bytes(data)
        except OSError as exc:
            self.status.setText(tr("Export failed: ") + str(exc))
            return
        self.status.setText(tr("Dieline saved: ") + str(path))

    def _set_export_enabled(self, enabled: bool) -> None:
        self.export_svg.setEnabled(enabled)
        self.export_dxf.setEnabled(enabled)

    @staticmethod
    def _mm(
        value: float, name: str, minimum: float = 1.0, maximum: float = 3000.0
    ) -> QDoubleSpinBox:
        spin = QDoubleSpinBox()
        spin.setObjectName(name)
        spin.setRange(minimum, maximum)
        spin.setDecimals(1)
        spin.setSuffix(" mm")
        spin.setValue(value)
        return spin

    @staticmethod
    def _count(value: int, name: str) -> QSpinBox:
        spin = QSpinBox()
        spin.setObjectName(name)
        spin.setRange(1, 50)
        spin.setValue(value)
        return spin


_REFUSALS = {
    "product_size_must_be_positive": "the product sizes must be greater than zero.",
    "counts_must_be_positive_integers": "the unit counts must be whole numbers of at least 1.",
    "clearance_must_be_non_negative": "the clearance cannot be negative.",
    "board_caliper_out_of_range": "the board caliper must be between 0.5 and 20 mm.",
    "glue_tab_out_of_range": (
        "the glue tab must be at least three board calipers wide and at most 100 mm."
    ),
    "glue_tab_wider_than_panel": "the glue tab is wider than the case's narrow side panel.",
    "declared_board_property_must_be_positive": "declared board values must be positive.",
}


class _DielinePreview(QLabel):
    """Draws the dieline to fit the label's own size; never forces the page wider."""

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("packlab.case.preview")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumSize(120, 260)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        self._svg: bytes | None = None

    def show_svg(self, svg: bytes | None) -> None:
        self._svg = svg
        self._redraw()

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 - Qt API
        super().resizeEvent(event)
        self._redraw()

    def _redraw(self) -> None:
        if self._svg is None:
            self.clear()
        else:
            self.setPixmap(_render(self._svg, self.size()))


def _mm3(values: tuple[float, float, float]) -> str:
    return " x ".join(f"{v:.1f}" for v in values) + " mm"


def _render(svg: bytes, size: QSize) -> QPixmap:
    renderer = QSvgRenderer(QByteArray(svg))
    natural = renderer.defaultSize()
    target = natural.scaled(
        max(size.width() - 8, 50), max(size.height() - 8, 50), Qt.AspectRatioMode.KeepAspectRatio
    )
    image = QImage(target, QImage.Format.Format_ARGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    renderer.render(painter)
    painter.end()
    return QPixmap.fromImage(image)


def _ask_path(suggested: str, file_filter: str) -> str | None:
    path, _ = QFileDialog.getSaveFileName(None, tr("Save dieline"), suggested, file_filter)
    return path or None


__all__ = ["ShippingCaseView"]
