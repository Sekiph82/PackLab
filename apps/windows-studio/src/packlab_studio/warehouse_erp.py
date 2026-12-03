"""ERP part of the Warehouse page (PL-0513 / PL-0510 / contract 7a).

* Register this PC with ERP: sign in at the company IdP with a fresh second factor
  (audience povu-erp-api), then ``POST /api/v1/identity/devices``; the device id is kept in
  the page settings (it is not a secret) and sent as X-Device-Id from then on.
* Plan a load: closed cases of the selected released item on pallets/containers, solved by
  ERP's single shared optimizer as the signed-in person (logistics.view). The answer is a
  proposal only: ERP keeps the loading and dispatch decision; axle loads are not checked.

Network work runs on worker threads; results reach the GUI through queued signals.
"""

from __future__ import annotations

import platform
import threading
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QWidget,
)

from packlab_core.desktop_signin import TokenSource, discover, sign_in
from packlab_core.erp_client import ERP_AUDIENCE, MFA_ACR, STEP_UP_MAX_AGE_S, ErpClient
from packlab_core.load_plan import LoadItem, LoadPlanError, LoadSpace, load_plan_request

from .i18n import tr


class _Bridge(QObject):
    registered = Signal(str)
    planned = Signal(object)
    failed = Signal(str)


def _size(parent: QWidget, value: float, maximum: float = 20000.0) -> QDoubleSpinBox:
    box = QDoubleSpinBox(parent)
    box.setRange(1.0, maximum)
    box.setDecimals(1)
    box.setSuffix(" mm")
    box.setValue(value)
    return box


class ErpPanel(QGroupBox):
    def __init__(
        self,
        settings: Callable[[], dict[str, str]],
        save_setting: Callable[[str, str], None],
        selected_item: Callable[[], dict[str, Any] | None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(tr("ERP: register this PC and plan loads"), parent)
        self.setObjectName("packlab.warehouse.erp")
        self._settings, self._save, self._selected = settings, save_setting, selected_item
        self.allow_loopback_http = False  # tests only
        self._token: Callable[[], str] | None = None
        self.bridge = _Bridge()
        self.bridge.registered.connect(self._on_registered)
        self.bridge.planned.connect(self._on_planned)
        self.bridge.failed.connect(self._on_failed)

        saved = settings()
        self.erp_url = QLineEdit(saved.get("erp_url", ""), self)
        self.erp_url.setPlaceholderText("https://erp.example.com")
        self.device_label = QLabel(self._device_text(saved.get("erp_device_id", "")), self)
        self.register_button = QPushButton(tr("Register this PC with ERP"), self)
        self.register_button.clicked.connect(self.register_pc)

        self.case_l, self.case_w, self.case_h = (_size(self, v) for v in (400.0, 300.0, 250.0))
        self.case_kg = QDoubleSpinBox(self)
        self.case_kg.setRange(0.001, 60000.0)
        self.case_kg.setDecimals(3)
        self.case_kg.setSuffix(" kg")
        self.case_kg.setValue(10.0)
        self.case_count = QSpinBox(self)
        self.case_count.setRange(1, 5000)
        self.case_count.setValue(40)
        self.rotate = QComboBox(self)
        for value, label in (("upright", "Keep upright"), ("none", "No rotation"), ("any", "Any")):
            self.rotate.addItem(tr(label), value)
        self.space_l, self.space_w, self.space_h = (
            _size(self, 1200.0),
            _size(self, 800.0, 5000.0),
            _size(self, 1500.0, 5000.0),
        )
        self.space_kg = QDoubleSpinBox(self)
        self.space_kg.setRange(0.001, 60000.0)
        self.space_kg.setSuffix(" kg")
        self.space_kg.setValue(1000.0)
        self.space_count = QSpinBox(self)
        self.space_count.setRange(1, 500)
        self.space_count.setValue(10)
        self.plan_button = QPushButton(tr("Plan load (ERP optimizer)"), self)
        self.plan_button.setObjectName("packlab.warehouse.plan")
        self.plan_button.clicked.connect(self.plan_load)
        self.result = QLabel("", self)
        self.result.setWordWrap(True)

        form = QFormLayout(self)
        form.addRow(tr("ERP address"), self.erp_url)
        row = QHBoxLayout()
        row.addWidget(self.register_button)
        row.addWidget(self.device_label, 1)
        form.addRow(row)
        case = QHBoxLayout()
        for widget in (self.case_l, self.case_w, self.case_h, self.case_kg, self.case_count):
            case.addWidget(widget)
        form.addRow(tr("Case L x W x H, gross weight, count"), case)
        form.addRow(tr("Orientation"), self.rotate)
        space = QHBoxLayout()
        for widget in (self.space_l, self.space_w, self.space_h, self.space_kg, self.space_count):
            space.addWidget(widget)
        form.addRow(tr("Pallet/space L x W x H, max weight, count"), space)
        form.addRow(self.plan_button)
        form.addRow(self.result)

    # --- device registration -----------------------------------------------------------------
    def register_pc(self) -> None:
        erp, settings = self._erp_url(), self._settings()
        issuer, app = settings.get("issuer", ""), self._app(settings)
        if not (erp and issuer):
            self._on_failed(tr("Enter the ERP address and the company sign-in first."))
            return
        self.register_button.setEnabled(False)
        self.result.setText(tr("Sign in with your second factor in the browser..."))
        loopback = self.allow_loopback_http

        def work() -> None:
            try:
                endpoints = discover(issuer, allow_loopback_http=loopback)
                tokens = sign_in(
                    endpoints,
                    app,
                    audience=ERP_AUDIENCE,
                    acr_values=MFA_ACR,
                    max_age_s=STEP_UP_MAX_AGE_S,
                )
                self._token = TokenSource(endpoints, app, tokens)
                self.register_with(erp, self._token)
            except Exception as error:  # noqa: BLE001 - shown to the person
                self.bridge.failed.emit(str(error) or type(error).__name__)

        threading.Thread(target=work, name="packlab-erp-register", daemon=True).start()

    def register_with(self, erp: str, token: Callable[[], str]) -> None:
        """Register with a token from a fresh second-factor sign-in; any thread."""
        client = ErpClient(erp, token, allow_loopback_http=self.allow_loopback_http)
        self.bridge.registered.emit(client.register_device(platform.node() or "PackLab PC"))

    # --- load planning -------------------------------------------------------------------------
    def plan_load(self) -> None:
        settings = self._settings()
        device, erp = settings.get("erp_device_id", ""), self._erp_url()
        issuer, app = settings.get("issuer", ""), self._app(settings)
        if not (erp and device):
            self._on_failed(tr("Register this PC with ERP first."))
            return
        item = self._selected() or {}
        try:
            request = load_plan_request(
                [
                    LoadSpace(
                        "space",
                        self.space_l.value(),
                        self.space_w.value(),
                        self.space_h.value(),
                        self.space_kg.value(),
                        self.space_count.value(),
                    )
                ],
                [
                    LoadItem(
                        str(item.get("id") or "case")[:80],
                        self.case_l.value(),
                        self.case_w.value(),
                        self.case_h.value(),
                        self.case_kg.value(),
                        self.case_count.value(),
                        rotate=str(self.rotate.currentData()),
                    )
                ],
            )
        except LoadPlanError as error:  # a size or count ERP would refuse
            self._on_failed(str(error))
            return
        self.plan_button.setEnabled(False)
        self.result.setText(tr("Asking the ERP optimizer..."))
        loopback = self.allow_loopback_http

        def work() -> None:
            try:
                token = self._token
                if token is None:  # a plain ERP sign-in; the device is already registered
                    endpoints = discover(issuer, allow_loopback_http=loopback)
                    tokens = sign_in(endpoints, app, audience=ERP_AUDIENCE)
                    token = self._token = TokenSource(endpoints, app, tokens)
                client = ErpClient(erp, token, allow_loopback_http=loopback, device_id=device)
                self.bridge.planned.emit(client.solve_load_plan(request))
            except Exception as error:  # noqa: BLE001 - shown to the person
                self.bridge.failed.emit(str(error) or type(error).__name__)

        threading.Thread(target=work, name="packlab-erp-plan", daemon=True).start()

    def use_token(self, token: Callable[[], str]) -> None:
        """An already signed-in ERP token (tests; or after register_pc)."""
        self._token = token

    # --- results -------------------------------------------------------------------------------
    def _on_registered(self, device: str) -> None:
        self._save("erp_device_id", device)
        self.device_label.setText(self._device_text(device))
        self.register_button.setEnabled(True)
        self.result.setText(tr("This PC is registered with ERP."))

    def _on_planned(self, plan: Any) -> None:
        self.plan_button.setEnabled(True)
        unplaced = sum(plan.unplaced.values())
        text = tr(
            "{state}: {spaces} pallet/space(s) used, {placed} placed, {unplaced} not placed."
        ).format(
            state=tr("Feasible") if plan.feasible else tr("Not feasible"),
            spaces=plan.bins_used,
            placed=sum(plan.placed_copies().values()),
            unplaced=unplaced,
        )
        self.result.setText(
            text
            + " "
            + tr("Proposal only: ERP keeps the load decision; axle loads are not checked.")
        )

    def _on_failed(self, text: str) -> None:
        self.register_button.setEnabled(True)
        self.plan_button.setEnabled(True)
        if "step_up_required" in text:
            text = tr("ERP needs a fresh second factor: register again and confirm it.")
        self.result.setText(tr("ERP: {reason}").format(reason=text))

    def _erp_url(self) -> str:
        value = self.erp_url.text().strip()
        if value:
            self._save("erp_url", value)
        return value

    @staticmethod
    def _app(settings: dict[str, str]) -> str:
        return settings.get("app_client") or "packlab-desktop"

    @staticmethod
    def _device_text(device: str) -> str:
        return (
            tr("Registered: {id}").format(id=device[:8] + "...")
            if device
            else tr("Not registered.")
        )


__all__ = ["ErpPanel"]
