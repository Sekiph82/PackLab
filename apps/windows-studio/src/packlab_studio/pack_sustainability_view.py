"""Pack Sustainability route (PL-0500, PL-0522): declare the components of one sales pack, their
masses, recycled content and the pack's recyclability class; see the figures and the
``sustainability`` block a spec release would carry. All arithmetic and checks come from
``packlab_core.pack_sustainability``; nothing here is inferred, certified or an LCA.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from packlab_core.pack_sustainability import (
    PACK_SUSTAINABILITY_CONTRACT,
    MassSource,
    MaterialFamily,
    PackComponent,
    PackSustainabilityError,
    erp_sustainability,
    pack_sustainability,
)

from .i18n import tr
from .wrap_label import WrapLabel

PathProvider = Callable[[str, str], str | None]  # (suggested name, filter) -> path
_NOT_DECLARED = -1.0  # recycled-content spin box value shown as "not declared"
_COLUMNS = (
    "Component",
    "Material",
    "Mass per unit (g)",
    "Units per pack",
    "Mass source",
    "Touches product",
    "Recycled content (%)",
    "Grade",  # PL-0499 engineering material fields, as declared
    "Colour",
)
_SOURCES = {
    MassSource.WEIGHED: "Weighed",
    MassSource.SUPPLIER_DECLARED: "Supplier declared",
    MassSource.ESTIMATED: "Estimated",
}


class PackSustainabilityView(QWidget):
    def __init__(
        self,
        save_provider: PathProvider | None = None,
        open_provider: PathProvider | None = None,
    ) -> None:
        super().__init__()
        self.setObjectName("packlab.route.pack-sustainability")
        self._save_path = save_provider or _ask_save_path
        self._open_path = open_provider or _ask_open_path
        self.figures: dict[str, object] | None = None
        self.erp_block: dict[str, object] | None = None

        self.product_mass = QDoubleSpinBox()
        self.product_mass.setObjectName("packlab.sustainability.product-mass")
        self.product_mass.setRange(0.0, 1_000_000.0)
        self.product_mass.setDecimals(1)
        self.product_mass.setSuffix(" g")
        self.product_mass.setValue(500.0)
        self.recyclability = QLineEdit()
        self.recyclability.setObjectName("packlab.sustainability.recyclability-class")
        self.recyclability.setMaxLength(40)
        self.recyclability.setPlaceholderText(tr("not declared"))
        self.recyclability.setAccessibleName(tr("Recyclability class (declared)"))
        form = QFormLayout()
        form.addRow(tr("Product net mass per pack"), self.product_mass)
        form.addRow(tr("Recyclability class (declared)"), self.recyclability)

        # A grid of plain widgets, not a QTableWidget: Qt does not expose table cell widgets
        # to UI Automation, so screen readers could not reach the inputs (real-app check).
        self.components = QGroupBox(tr("Components of one sales pack"))
        self.components.setObjectName("packlab.sustainability.components")
        self._grid = QGridLayout(self.components)
        for col, text in enumerate(_COLUMNS):
            header = QLabel(tr(text))
            header.setWordWrap(True)  # long Turkish headers take two lines, not a scrollbar
            self._grid.addWidget(header, 0, col)
        self._grid.setColumnStretch(0, 1)  # spare width goes to the component name
        self._grid.setColumnStretch(0, 1)
        self._cells: list[tuple[QWidget, ...]] = []
        self.add_button = QPushButton(tr("Add component"))
        self.add_button.setObjectName("packlab.sustainability.add")
        self.add_button.clicked.connect(lambda: self.add_component())

        self.summary = WrapLabel("")
        self.summary.setObjectName("packlab.sustainability.summary")
        self.summary.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.release = WrapLabel("")
        self.release.setObjectName("packlab.sustainability.release-block")
        self.release.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.save_button = QPushButton(tr("Save declaration (JSON)…"))
        self.save_button.setObjectName("packlab.sustainability.save")
        self.open_button = QPushButton(tr("Open declaration…"))
        self.open_button.setObjectName("packlab.sustainability.open")
        self.save_button.clicked.connect(self._save)
        self.open_button.clicked.connect(self._open)
        self.status = WrapLabel("")
        self.status.setObjectName("packlab.sustainability.status")

        rows = QHBoxLayout()
        rows.addWidget(self.add_button)
        rows.addStretch(1)
        files = QHBoxLayout()
        files.addWidget(self.save_button)
        files.addWidget(self.open_button)
        files.addStretch(1)
        body = QWidget()
        column = QVBoxLayout(body)
        column.addWidget(
            WrapLabel(
                tr(
                    "Declare what one sales pack is made of. The figures are arithmetic on "
                    "these declarations: not a life-cycle assessment, EPR filing or certified "
                    "claim. The recyclability class is what you declare; PackLab never infers it."
                )
            )
        )
        column.addLayout(form)
        column.addWidget(self.components)
        column.addLayout(rows)
        column.addWidget(self.summary)
        column.addWidget(self.release)
        column.addLayout(files)
        column.addWidget(self.status)
        column.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(body)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)

        self.product_mass.valueChanged.connect(self.recompute)
        self.recyclability.textChanged.connect(self.recompute)
        self.recompute()

    # --- rows -------------------------------------------------------------------------------

    def add_component(self, component: dict[str, Any] | None = None) -> int:
        c = component or {}
        row = len(self._cells)
        name = QLineEdit(str(c.get("name") or ""))
        name.setPlaceholderText(tr("e.g. bottle, cap, label"))
        material = QComboBox()
        for family in MaterialFamily:
            material.addItem(str(family), str(family))
        material.setCurrentIndex(max(0, material.findData(c.get("material_family", "HDPE"))))
        mass = QDoubleSpinBox()
        mass.setRange(0.0, 100_000.0)
        mass.setDecimals(2)
        mass.setValue(float(c.get("mass_g") or 0.0))
        units = QSpinBox()
        units.setRange(1, 10_000)
        units.setValue(int(c.get("units_per_pack") or 1))
        source = QComboBox()
        for value, text in _SOURCES.items():
            source.addItem(tr(text), str(value))
        source.setCurrentIndex(max(0, source.findData(c.get("mass_source", "WEIGHED"))))
        for combo in (material, source):  # not as wide as the longest choice: fits 1280 px
            combo.setSizeAdjustPolicy(
                QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
            )
            combo.setMinimumContentsLength(8)
        name.setMinimumWidth(90)
        contact = QCheckBox()
        contact.setChecked(bool(c.get("product_contact", False)))
        recycled = QDoubleSpinBox()
        recycled.setRange(_NOT_DECLARED, 100.0)
        recycled.setDecimals(1)
        recycled.setSpecialValueText(tr("not declared"))
        pct = c.get("recycled_content_pct")
        recycled.setValue(_NOT_DECLARED if pct is None else float(pct))
        grade = QLineEdit(str(c.get("material_grade") or ""))
        grade.setPlaceholderText(tr("e.g. blow moulding"))
        colour = QLineEdit(str(c.get("colour") or ""))
        colour.setPlaceholderText(tr("e.g. natural"))
        for field in (grade, colour):
            field.setMaxLength(80)
        remove = QPushButton(tr("Remove"))
        cells = (name, material, mass, units, source, contact, recycled, grade, colour, remove)
        self._cells.append(cells)
        remove.clicked.connect(lambda: self.remove_component(self._cells.index(cells)))
        self._place_rows()
        for field in (name, grade, colour):
            field.textChanged.connect(self.recompute)
        for combo in (material, source):
            combo.currentIndexChanged.connect(self.recompute)
        for spin in (mass, units, recycled):
            spin.valueChanged.connect(self.recompute)
        contact.toggled.connect(self.recompute)
        self.recompute()
        return row

    def row_count(self) -> int:
        return len(self._cells)

    def cell(self, row: int, col: int) -> QWidget:
        """Column ``col`` (see ``_COLUMNS``; 9 = the row's Remove button) of row ``row``."""
        return self._cells[row][col]

    def remove_component(self, row: int) -> None:
        for widget in self._cells.pop(row):
            self._grid.removeWidget(widget)
            widget.hide()  # out of view and the accessibility tree now, not at the next loop
            widget.deleteLater()
        self._place_rows()
        self.recompute()

    def _place_rows(self) -> None:
        """(Re)place every row in the grid; names, ids and Tab order follow the row number."""
        previous: QWidget = self.recyclability
        for row, cells in enumerate(self._cells):
            for col, widget in enumerate(cells):
                text = tr("Remove component") if col == len(_COLUMNS) else tr(_COLUMNS[col])
                widget.setObjectName(f"packlab.sustainability.r{row}.c{col}")
                widget.setAccessibleName(f"{text} {row + 1}")
                self._grid.addWidget(widget, row + 1, col)
                QWidget.setTabOrder(previous, widget)
                previous = widget
        QWidget.setTabOrder(previous, self.add_button)

    def _rows(self) -> list[dict[str, Any]]:
        """What each row holds, in the shape ``add_component`` takes."""
        out = []
        for row in range(len(self._cells)):
            cell = self.cell
            pct = cast(QDoubleSpinBox, cell(row, 6)).value()
            out.append(
                {
                    "component_id": f"c{row + 1}",
                    "name": cast(QLineEdit, cell(row, 0)).text(),
                    "material_family": cast(QComboBox, cell(row, 1)).currentData(),
                    "mass_g": cast(QDoubleSpinBox, cell(row, 2)).value(),
                    "units_per_pack": cast(QSpinBox, cell(row, 3)).value(),
                    "mass_source": cast(QComboBox, cell(row, 4)).currentData(),
                    "product_contact": cast(QCheckBox, cell(row, 5)).isChecked(),
                    "recycled_content_pct": None if pct < 0.0 else pct,  # below 0: not declared
                    "material_grade": cast(QLineEdit, cell(row, 7)).text().strip() or None,
                    "colour": cast(QLineEdit, cell(row, 8)).text().strip() or None,
                }
            )
        return out

    def _components(self) -> list[PackComponent]:
        return [PackComponent(**row) for row in self._rows()]

    def _fill(self, rows: list[dict[str, Any]], product_mass: float, klass: str) -> None:
        while self._cells:
            for widget in self._cells.pop():
                self._grid.removeWidget(widget)
                widget.hide()
                widget.deleteLater()
        for row in rows:
            self.add_component(row)
        self.product_mass.setValue(product_mass)
        self.recyclability.setText(klass)
        self.recompute()

    # --- figures ----------------------------------------------------------------------------

    def recompute(self) -> None:
        self.figures = self.erp_block = None
        self.status.setText("")  # an earlier "saved" line belongs to earlier inputs
        klass = self.recyclability.text().strip() or None
        try:
            figures = pack_sustainability(
                self._components(), self.product_mass.value(), recyclability_class=klass
            )
        except PackSustainabilityError as exc:
            code = str(exc)
            self.summary.setText(tr("Cannot compute: ") + tr(_REFUSALS.get(code, code)))
            self.release.setText("")
            self.save_button.setEnabled(False)
            return
        self.figures = figures
        split = figures["material_mass_share_pct"]
        assert isinstance(split, dict)
        recycled = figures["recycled_content_pct_of_declared_mass"]
        lines = [
            tr("Pack mass: ") + f"{figures['pack_mass_g']:.2f} g",
            tr("Pack-to-product ratio: ") + f"{figures['pack_to_product_ratio']:.4f}",
            tr("Material split: ") + ", ".join(f"{k} {v:.1f} %" for k, v in split.items()),
            tr("Recycled content (of declared mass): ")
            + (tr("not declared") if recycled is None else f"{recycled:.1f} %")
            + " ("
            + tr("declared for {pct} % of the pack mass").format(
                pct=f"{figures['recycled_content_declaration_coverage_pct']:.1f}"
            )
            + ")",
            tr("Recyclability class: ") + (klass or tr("not declared")),
            tr("Status: ")
            + (tr("DECLARED") if figures["figure_status"] == "DECLARED" else tr("ESTIMATE")),
            tr("Revision: ") + str(figures["revision_id"]),
        ]
        self.summary.setText("\n".join(lines))
        try:
            self.erp_block = erp_sustainability(figures)
        except PackSustainabilityError as exc:
            code = str(exc)
            self.release.setText(tr("Not releasable: ") + tr(_REFUSALS.get(code, code)))
        else:
            self.release.setText(
                tr("Spec release sustainability block: ")
                + json.dumps(self.erp_block, sort_keys=True, ensure_ascii=False)
            )
        self.save_button.setEnabled(True)

    # --- files ------------------------------------------------------------------------------

    def _save(self) -> None:
        if self.figures is None:
            return
        suffix = str(self.figures["revision_id"]).split(":")[-1][:12]
        path = self._save_path(f"pack-sustainability-{suffix}.json", "JSON (*.json)")
        if not path:
            return
        if not path.lower().endswith(".json"):
            path += ".json"
        document = dict(self.figures)
        if self.erp_block is not None:
            document["erp_sustainability"] = self.erp_block
        try:
            Path(path).write_text(
                json.dumps(document, indent=2, sort_keys=True, ensure_ascii=False), "utf-8"
            )
        except OSError as exc:
            self.status.setText(tr("Save failed: ") + str(exc))
            return
        self.status.setText(tr("Declaration saved: ") + str(path))

    def _open(self) -> None:
        path = self._open_path("", "JSON (*.json)")
        if not path:
            return
        not_ours = tr("not a PackLab pack sustainability declaration")
        try:
            document = json.loads(Path(path).read_text("utf-8"))
            if not isinstance(document, dict) or document.get("contract") != (
                PACK_SUSTAINABILITY_CONTRACT
            ):
                raise ValueError(not_ours)
            components = document["components"]
            if not isinstance(components, list) or not all(isinstance(c, dict) for c in components):
                raise ValueError(not_ours)
            # Rebuilt by the core validators, never by the widgets' clamping and defaults
            # (review V01 MEDIUM-1/2); a file edited after saving no longer matches its id.
            figures = pack_sustainability(
                [PackComponent(**c) for c in components],
                document["product_net_mass_g"],
                recyclability_class=document.get("recyclability_class"),
            )
            if figures["revision_id"] != document.get("revision_id"):
                raise ValueError(tr("the file was changed after it was saved"))
        except PackSustainabilityError as exc:
            code = str(exc)
            self.status.setText(tr("Cannot open: ") + tr(_REFUSALS.get(code, code)))
            return
        except (OSError, ValueError, KeyError, TypeError, RecursionError) as exc:
            self.status.setText(
                tr("Cannot open: ") + (str(exc) if isinstance(exc, ValueError) else not_ours)
            )
            return
        previous = (self._rows(), self.product_mass.value(), self.recyclability.text())
        try:
            self._fill(
                list(components),
                float(document["product_net_mass_g"]),
                str(document.get("recyclability_class") or ""),
            )
            shown = self.figures
        except (OverflowError, ValueError, TypeError):  # e.g. units beyond a Qt int (V01-R1)
            shown = None
        if shown is None or shown["revision_id"] != figures["revision_id"]:
            self._fill(*previous)  # the page could not show the file exactly: keep what was here
            self.status.setText(
                tr("Cannot open: ")
                + tr(
                    "the file holds values this page cannot show exactly (component ids, "
                    "material code/grade/colour, or more decimals than the page keeps)."
                )
            )
            return
        self.status.setText(tr("Declaration opened: ") + str(path))


_REFUSALS = {
    "components_required": "add at least one component.",
    "component_id_and_name_required": "every component needs a name.",
    "mass_must_be_positive": "every component mass must be greater than zero.",
    "product_mass_must_be_positive": "the product net mass must be greater than zero.",
    "recyclability_class_must_be_printable_text": (
        "the recyclability class must be printable text."
    ),
    "recyclability_class_must_be_1_to_40_characters": (
        "the recyclability class must be 1 to 40 characters."
    ),
    "recyclability_class_must_be_text": "the recyclability class must be text.",
    "unknown_material_family": "the material is not one PackLab knows.",
    "unknown_mass_source": "the mass source is not one PackLab knows.",
    "product_contact_must_be_true_or_false": "'touches product' must be true or false.",
    "recycled_content_out_of_range": "recycled content must be between 0 and 100 %.",
    "units_per_pack_must_be_positive": "units per pack must be a whole number of at least 1.",
    "duplicate_component_id": "two components have the same id.",
    "estimated_mass_not_releasable": (
        "a component mass is estimated; a release needs weighed or supplier-declared masses."
    ),
}


def _ask_save_path(suggested: str, file_filter: str) -> str | None:
    path, _ = QFileDialog.getSaveFileName(None, tr("Save declaration"), suggested, file_filter)
    return path or None


def _ask_open_path(suggested: str, file_filter: str) -> str | None:
    path, _ = QFileDialog.getOpenFileName(None, tr("Open declaration"), suggested, file_filter)
    return path or None


__all__ = ["PackSustainabilityView"]
