"""Neck finish / closure dialog (PL-0524) for the revolved Design Model in Measure & Design.

The owner types the finish (T, E, I, H, S, pitch, turns, starts, flank angle, seal land) and
optionally the cap thread; ``packlab_core.closure_thread_profile`` validates, checks the
nominal fit and attaches them as a new Design Model revision. Values stay mm_unverified and
are not for mould use; the codes are shown verbatim as audit identifiers.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from typing import Any

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from packlab_core.closure_thread_export import export_closure_thread, finish_from_model
from packlab_core.closure_thread_profile import (
    BottleFinishThread,
    CapThread,
    ClosureThreadAttachment,
    ClosureThreadError,
    attach_closure_thread,
    closure_thread_stale_codes,
)
from packlab_core.revolved_design_model import RevolvedDesignModel

from . import measure_design as md
from .i18n import tr
from .wrap_label import WrapLabel

# (BottleFinishThread field, English label, unit suffix)
FINISH_FIELDS = (
    ("t_diameter", "T - thread crest diameter", " mm"),
    ("e_diameter", "E - thread root diameter", " mm"),
    ("i_diameter", "I - bore diameter", " mm"),
    ("h_height", "H - finish height", " mm"),
    ("s_start", "S - top to thread start", " mm"),
    ("pitch", "Pitch", " mm"),
    ("turns", "Turns", ""),
    ("flank_angle_degrees", "Flank angle", " °"),
    ("seal_land_width", "Seal land width", " mm"),
    ("seal_diameter", "Seal diameter", " mm"),
)
CAP_FIELDS = (
    ("major_diameter", "Cap major diameter", " mm"),
    ("minor_diameter", "Cap minor diameter", " mm"),
    ("pitch", "Cap pitch", " mm"),
)
UNVERIFIED_NOTE = "mm_unverified, not for mould use"


def _spin(name: str, suffix: str, parent: QWidget) -> QDoubleSpinBox:
    spin = QDoubleSpinBox(parent)
    spin.setObjectName(f"packlab.closure.{name}")
    spin.setRange(0.0, 500.0)
    spin.setDecimals(3)
    spin.setSuffix(suffix)
    return spin


class ClosureThreadDialog(QDialog):
    """Emits ``attached`` with the new ``md.DesignState`` after a successful attach."""

    attached = Signal(object)

    def __init__(
        self,
        design: md.DesignState,
        actor_id: str,
        choose_directory: Callable[[str], str],
        parent: QWidget | None = None,
        *,
        saved_revision: Callable[[], str | None] = lambda: None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("packlab.measure.closure-dialog")
        self.setWindowTitle(tr("Neck finish / closure"))
        self.design = design
        self.actor_id = actor_id
        self.choose_directory = choose_directory
        self.saved_revision = saved_revision  # revision id last saved by the view, if any
        self.attachment: ClosureThreadAttachment | None = None
        self.finish = {name: _spin(name, suffix, self) for name, _label, suffix in FINISH_FIELDS}
        self.starts = QSpinBox(self)
        self.starts.setObjectName("packlab.closure.starts")
        self.starts.setRange(1, 12)
        form = QFormLayout()
        for name, label, _suffix in FINISH_FIELDS:
            form.addRow(tr(label), self.finish[name])
        form.addRow(tr("Thread starts"), self.starts)
        self.cap_box = QGroupBox(tr("Cap thread (optional)"), self)
        self.cap_box.setObjectName("packlab.closure.cap")
        self.cap_box.setCheckable(True)
        self.cap_box.setChecked(False)
        self.cap = {name: _spin(f"cap-{name}", suffix, self) for name, _label, suffix in CAP_FIELDS}
        cap_form = QFormLayout(self.cap_box)
        for name, label, _suffix in CAP_FIELDS:
            cap_form.addRow(tr(label), self.cap[name])
        self.unverified = WrapLabel(tr(UNVERIFIED_NOTE), self)
        self.unverified.setObjectName("packlab.closure.unverified")
        self.outcome = WrapLabel("", self)
        self.outcome.setObjectName("packlab.closure.outcome")
        self.attach_button = QPushButton(tr("Attach to Design Model"), self)
        self.attach_button.setObjectName("packlab.closure.attach")
        self.attach_button.clicked.connect(self.attach)
        self.export_button = QPushButton(tr("Export thread geometry (STEP + GLB)…"), self)
        self.export_button.setObjectName("packlab.closure.export")
        self.export_button.clicked.connect(self.export)
        close = QPushButton(tr("Close"), self)
        close.clicked.connect(self.accept)
        buttons = QHBoxLayout()
        for widget in (self.attach_button, self.export_button):
            buttons.addWidget(widget)
        buttons.addStretch(1)
        buttons.addWidget(close)
        layout = QVBoxLayout(self)
        layout.addWidget(self.unverified)
        layout.addLayout(form)
        layout.addWidget(self.cap_box)
        layout.addLayout(buttons)
        layout.addWidget(self.outcome)
        self._prefill()

    def _revolved(self) -> RevolvedDesignModel:
        # Attach on the latest revision (it carries the fit evidence forward).
        return replace(self.design.revolved, model=self.design.model)

    def _prefill(self) -> None:
        """Show values already on the model and whether its neck changed since."""
        try:
            recorded = finish_from_model(self.design.model)
        except ClosureThreadError:
            self.export_button.setEnabled(False)
            self.outcome.setText(tr("No closure thread on this Design Model yet."))
            return
        for name, spin in self.finish.items():
            spin.setValue(getattr(recorded, name))
        self.starts.setValue(recorded.starts)
        self.outcome.setText(self._stale_text())

    def _stale_text(self) -> str:
        stale = closure_thread_stale_codes(self._revolved())
        return tr("Stale codes: ") + (", ".join(stale) if stale else tr("none"))

    def attach(self) -> None:
        try:
            values: dict[str, Any] = {name: spin.value() for name, spin in self.finish.items()}
            finish = BottleFinishThread(**values, starts=self.starts.value())
            cap_values: dict[str, Any] = {name: spin.value() for name, spin in self.cap.items()}
            cap = CapThread(**cap_values) if self.cap_box.isChecked() else None
            result = attach_closure_thread(
                self._revolved(),
                finish,
                cap,
                actor_id=self.actor_id,
                reason="Studio: neck finish / closure entered by the owner.",
                created_at_utc=md._now(),
            )
        except ClosureThreadError as error:
            self.outcome.setText(tr("Refused: ") + str(error) + f" ({tr(UNVERIFIED_NOTE)})")
            return
        self.attachment = result
        self.design = replace(
            self.design,
            model=result.model,
            history=(*self.design.history, result.model.revision_id),
        )
        self.export_button.setEnabled(True)
        fit = result.fit_check
        self.outcome.setText(
            "\n".join(
                (
                    tr("Fit status: ") + fit.status.value,
                    tr("Fit codes: ") + (", ".join(fit.codes) or tr("none")),
                    tr("Review codes: ") + ", ".join(result.review_codes),
                    self._stale_text(),
                    tr("Revision: ") + result.model.revision_id[:26] + "…",
                    tr(UNVERIFIED_NOTE),
                )
            )
        )
        self.attached.emit(self.design)

    def export(self) -> None:
        directory = self.choose_directory(tr("Export closure thread to folder"))
        if not directory:
            return
        try:
            done = export_closure_thread(
                self.design.model,
                directory,
                stale_codes=closure_thread_stale_codes(self._revolved()),
                source_revision_saved=self.saved_revision() == self.design.model.revision_id,
            )
        except ClosureThreadError as error:
            self.outcome.setText(tr("Refused: ") + str(error) + f" ({tr(UNVERIFIED_NOTE)})")
            return
        except (OSError, ValueError) as error:
            self.outcome.setText(tr("Export failed: ") + str(error))
            return
        self.outcome.setText(
            tr("Exported: ")
            + f"{done.step_path.name}, {done.glb_path.name}, {done.metadata_path.name} "
            + f"({tr(UNVERIFIED_NOTE)})"
        )
