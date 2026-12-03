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
from typing import Any, cast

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
    # every result carries the session it was started in: a result of a session already
    # forgotten (Sign out, another person) is dropped
    registered = Signal(object)  # (session, device, erp, token, key)
    planned = Signal(object)  # (session, plan, token, key)
    failed = Signal(object)  # (session, text)


def _size(parent: QWidget, value: float, maximum: float = 20000.0) -> QDoubleSpinBox:
    box = QDoubleSpinBox(parent)
    box.setRange(1.0, maximum)
    box.setDecimals(1)
    box.setSuffix(" mm")
    box.setValue(value)
    return box


def _row(*widgets: QWidget) -> QHBoxLayout:
    row = QHBoxLayout()
    for widget in widgets:
        row.addWidget(widget)
    row.addStretch(1)
    return row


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
        # the ERP token lives in memory only and only for the (ERP, issuer, app) it was got for
        self._token: Callable[[], str] | None = None
        self._token_for: tuple[str, str, str] | None = None
        self._session = 0
        self._busy = False
        self.bridge = _Bridge(self)  # destroyed with the panel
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
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)  # fits 1280 px
        form.addRow(tr("ERP address"), self.erp_url)
        row = QHBoxLayout()
        row.addWidget(self.register_button)
        row.addWidget(self.device_label, 1)
        form.addRow(row)
        form.addRow(tr("Case L x W x H"), _row(self.case_l, self.case_w, self.case_h))
        form.addRow(tr("Case weight, count"), _row(self.case_kg, self.case_count))
        form.addRow(tr("Orientation"), self.rotate)
        form.addRow(tr("Pallet/space L x W x H"), _row(self.space_l, self.space_w, self.space_h))
        form.addRow(tr("Pallet max weight, count"), _row(self.space_kg, self.space_count))
        form.addRow(self.plan_button)
        form.addRow(self.result)

    # --- device registration -----------------------------------------------------------------
    def register_pc(self) -> None:
        if self._busy:
            return
        erp, key = self._erp_url(), self._key()
        if not (erp and key[1]):
            self._show(tr("Enter the ERP address and the company sign-in first."))
            return
        session, loopback, bridge = self._begin(), self.allow_loopback_http, self.bridge
        self.result.setText(tr("Sign in with your second factor in the browser..."))

        # the worker holds no reference to the panel: a Qt widget must never be freed by it
        def work() -> None:
            try:
                endpoints = discover(key[1], allow_loopback_http=loopback)
                tokens = sign_in(
                    endpoints,
                    key[2],
                    audience=ERP_AUDIENCE,
                    acr_values=MFA_ACR,
                    max_age_s=STEP_UP_MAX_AGE_S,
                )
                token = TokenSource(endpoints, key[2], tokens)
                _register(bridge, erp, token, loopback, session, key)
            except Exception as error:  # noqa: BLE001 - shown to the person
                _emit(bridge.failed, (session, str(error) or type(error).__name__))

        threading.Thread(target=work, name="packlab-erp-register", daemon=True).start()

    def register_with(self, erp: str, token: Callable[[], str]) -> None:
        """Register with a token from a fresh second-factor sign-in (tests)."""
        _register(self.bridge, erp, token, self.allow_loopback_http, self._session, None)

    # --- load planning -------------------------------------------------------------------------
    def plan_load(self) -> None:
        if self._busy:
            return
        settings, erp, key = self._settings(), self._erp_url(), self._key()
        device = settings.get("erp_device_id", "")
        if not (erp and device and settings.get("erp_device_url") == erp):
            self._show(tr("Register this PC with ERP first."))  # also: another ERP address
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
            self._show(str(error))
            return
        token = self._token if self._token_for == key else None
        session, loopback, bridge = self._begin(), self.allow_loopback_http, self.bridge
        self.result.setText(tr("Asking the ERP optimizer..."))

        def work() -> None:
            try:
                signed = token
                if signed is None:  # a plain ERP sign-in; the device is already registered
                    endpoints = discover(key[1], allow_loopback_http=loopback)
                    tokens = sign_in(endpoints, key[2], audience=ERP_AUDIENCE)
                    signed = TokenSource(endpoints, key[2], tokens)
                client = ErpClient(erp, signed, allow_loopback_http=loopback, device_id=device)
                plan = client.solve_load_plan(request)
                _emit(bridge.planned, (session, plan, signed, key))
            except Exception as error:  # noqa: BLE001 - shown to the person
                _emit(bridge.failed, (session, str(error) or type(error).__name__))

        threading.Thread(target=work, name="packlab-erp-plan", daemon=True).start()

    def use_token(self, token: Callable[[], str]) -> None:
        """An already signed-in ERP token for the current ERP address and sign-in (tests)."""
        self._token, self._token_for = token, self._key()

    def forget(self, *, revoke: bool = True) -> Callable[[], str] | None:
        """Sign out / another person: drop the ERP token (revoked at the IdP in the
        background unless ``revoke`` is False: then the caller gets it to revoke in order);
        late results are ignored."""
        self._session += 1
        token, self._token, self._token_for = self._token, None, None
        self._end()
        if revoke:
            revoke_later(token)
            return None
        return token

    # --- results -------------------------------------------------------------------------------
    def _on_registered(self, payload: object) -> None:
        session, device, erp, token, key = cast(
            tuple[int, str, str, Callable[[], str], tuple[str, str, str] | None], payload
        )
        if session != self._session:
            return
        self._save("erp_url", erp)
        self._save("erp_device_url", erp)  # the device belongs to this ERP only
        self._save("erp_device_id", device)
        if key is not None:
            self._token, self._token_for = token, key
        self.device_label.setText(self._device_text(device))
        self._end()
        self.result.setText(tr("This PC is registered with ERP."))

    def _on_planned(self, payload: object) -> None:
        session, plan, token, key = cast(
            tuple[int, Any, Callable[[], str], tuple[str, str, str]], payload
        )
        if session != self._session:
            return
        self._token, self._token_for = token, key
        self._end()
        text = tr(
            "{state}: {spaces} pallet/space(s) used, {placed} placed, {unplaced} not placed."
        ).format(
            state=tr("Feasible") if plan.feasible else tr("Not feasible"),
            spaces=plan.bins_used,
            placed=sum(plan.placed_copies().values()),
            unplaced=sum(plan.unplaced.values()),
        )
        self.result.setText(
            text
            + " "
            + tr("Proposal only: ERP keeps the load decision; axle loads are not checked.")
        )

    def _on_failed(self, payload: object) -> None:
        session, text = cast(tuple[int, str], payload)
        if session != self._session:
            return
        self._end()
        if "step_up_required" in text:
            text = tr("ERP needs a fresh second factor: register again and confirm it.")
        self._show(text)

    def _show(self, text: str) -> None:
        self.result.setText(tr("ERP: {reason}").format(reason=text))

    def _begin(self) -> int:
        self._busy = True  # one ERP job at a time: one browser sign-in, one token
        self.register_button.setEnabled(False)
        self.plan_button.setEnabled(False)
        return self._session

    def _end(self) -> None:
        self._busy = False
        self.register_button.setEnabled(True)
        self.plan_button.setEnabled(True)

    def _erp_url(self) -> str:
        return self.erp_url.text().strip().rstrip("/")

    def _key(self) -> tuple[str, str, str]:
        settings = self._settings()
        return (self._erp_url(), settings.get("issuer", ""), self._app(settings))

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


def _register(
    bridge: _Bridge,
    erp: str,
    token: Callable[[], str],
    loopback: bool,
    session: int,
    key: tuple[str, str, str] | None,
) -> None:
    client = ErpClient(erp, token, allow_loopback_http=loopback)
    device = client.register_device(platform.node() or "PackLab PC")
    _emit(bridge.registered, (session, device, erp, token, key))


def _emit(signal: Any, value: object) -> None:
    """Emit from a background thread; the page may already be gone (then nobody listens)."""
    try:
        signal.emit(value)
    except RuntimeError:  # the bridge's Qt object was deleted with the page
        pass


def revoke_token(token: object) -> None:
    """Revoke a signed-in refresh token at the IdP now (best effort, any thread)."""
    if isinstance(token, TokenSource):
        token.revoke()


def revoke_later(token: object) -> None:
    """Revoke on a background thread: signing out on this computer never waits for, or
    depends on, the IdP. The thread holds the token source only, never a widget."""
    if isinstance(token, TokenSource):
        threading.Thread(
            target=revoke_token, args=(token,), name="packlab-revoke", daemon=True
        ).start()


__all__ = ["ErpPanel", "revoke_later", "revoke_token"]
