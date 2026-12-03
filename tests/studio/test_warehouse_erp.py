"""PL-0513 / contract 7a: the Warehouse page registers this PC with ERP and asks ERP's load
optimizer for a proposal, against a local MOCK of ERP (not the real ERP)."""

# ruff: noqa: F811 - pytest fixture "erp" is imported and used as an argument

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

import pytest
from tests.core.test_erp_client import MockErp, erp  # noqa: F401 - fixture

from packlab_core.erp_client import ClientCredentials, ErpRequestError
from packlab_studio.app import create_application
from packlab_studio.i18n import tr
from packlab_studio.warehouse_view import WarehouseView

DEVICE = "7e57de01-0000-4000-8000-000000000001"  # what the mock ERP hands out


@pytest.fixture()
def qt_app(monkeypatch):  # noqa: ANN201
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    return create_application(["packlab-warehouse-erp-test"])


def _wait(app, condition, seconds: float = 15.0) -> None:  # noqa: ANN001
    deadline = time.monotonic() + seconds
    while not condition() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.05)
    assert condition()


def test_register_this_pc_then_plan_a_load_as_a_person(
    qt_app,
    erp: MockErp,
    tmp_path: Path,  # noqa: ANN001
) -> None:
    (tmp_path / "server.json").write_text(json.dumps({"server_url": "https://pl.example"}))
    view = WarehouseView(tmp_path)
    panel = view.erp
    panel.allow_loopback_http = True
    panel.erp_url.setText(erp.base)
    token = ClientCredentials(
        erp.base + "/token", "packlab-server", "s3cret", allow_loopback_http=True
    )

    panel.plan_button.click()  # not registered yet: nothing is sent
    assert panel.result.text() == tr("ERP: {reason}").format(
        reason=tr("Register this PC with ERP first.")
    )
    assert erp.load_requests == []

    with pytest.raises(ErpRequestError, match="step_up_required"):  # no fresh second factor
        panel.register_with(erp.base, token)
    erp.step_up_fresh = True
    panel.register_with(erp.base, token)
    settings = json.loads((tmp_path / "server.json").read_text())
    assert settings["erp_device_id"] == DEVICE and settings["erp_url"] == erp.base
    assert settings["erp_device_url"] == erp.base  # the device belongs to this ERP only
    assert settings["server_url"] == "https://pl.example"  # the server settings are kept
    assert erp.device_requests[-1]["app"] == "packlab"

    panel.use_token(token)
    panel.case_count.setValue(12)
    panel.plan_button.click()
    _wait(qt_app, lambda: panel.plan_button.isEnabled())
    assert erp.load_paths[-1] == "/api/v1/logistics/load-plans/solve"  # the person's route
    assert erp.device_ids[-1] == DEVICE
    sent = erp.load_requests[-1]
    assert sent["items"][0]["copies"] == 12 and sent["items"][0]["rotate"] == "upright"
    assert sent["bins"][0]["length_mm"] == 1200
    done = tr(
        "{state}: {spaces} pallet/space(s) used, {placed} placed, {unplaced} not placed."
    ).format(state=tr("Feasible"), spaces=1, placed=12, unplaced=0)
    assert panel.result.text().startswith(done)

    erp.load_optimizer_missing = True  # an ERP refusal: shown, and the buttons come back
    panel.plan_button.click()
    _wait(qt_app, lambda: panel.plan_button.isEnabled())
    assert "load_optimizer_not_configured" in panel.result.text()
    assert panel.register_button.isEnabled()

    asked = len(erp.load_requests)
    panel.erp_url.setText("https://other-erp.example")  # the token and device stay with ERP 1
    panel.plan_button.click()
    assert panel.result.text() == tr("ERP: {reason}").format(
        reason=tr("Register this PC with ERP first.")
    )
    assert len(erp.load_requests) == asked
    panel.erp_url.setText(erp.base)

    again = WarehouseView(tmp_path)  # the device and ERP address are remembered
    assert again.erp.erp_url.text() == erp.base
    assert DEVICE[:8] in again.erp.device_label.text()


def test_erp_refusals_are_shown_in_plain_words(qt_app, tmp_path: Path) -> None:  # noqa: ANN001
    view = WarehouseView(tmp_path)
    panel = view.erp
    panel._on_failed((panel._session, "step_up_required: fresh MFA needed"))
    assert (
        tr("ERP needs a fresh second factor: register again and confirm it.") in panel.result.text()
    )
    panel.register_pc()  # no ERP address, no company sign-in: no browser is opened
    assert tr("Enter the ERP address and the company sign-in first.") in panel.result.text()
    assert panel.register_button.isEnabled()


def test_register_and_plan_through_the_company_sign_in(
    qt_app,
    erp: MockErp,
    tmp_path: Path,
    monkeypatch,  # noqa: ANN001
) -> None:
    """The real worker path: MFA sign-in, register, plan; Sign out drops the ERP token and a
    late answer of the forgotten session is ignored."""
    from functools import partial

    from tests.core.test_desktop_signin import MockIdp, _browser

    from packlab_studio import warehouse_erp

    idp = MockIdp()
    threading.Thread(target=idp.serve_forever, daemon=True).start()
    monkeypatch.setattr(
        warehouse_erp, "sign_in", partial(warehouse_erp.sign_in, open_browser=_browser)
    )
    erp.valid_tokens.add("at-1")  # what the mock IdP hands out
    erp.step_up_fresh = True
    try:
        (tmp_path / "server.json").write_text(json.dumps({"issuer": idp.issuer}))
        view = WarehouseView(tmp_path)
        panel = view.erp
        panel.allow_loopback_http = True
        panel.erp_url.setText(erp.base)
        panel.register_button.click()
        assert not panel.plan_button.isEnabled()  # one ERP job at a time
        _wait(qt_app, lambda: panel.register_button.isEnabled())
        assert panel.result.text() == tr("This PC is registered with ERP.")
        mfa = idp.seen_queries[-1]
        assert mfa["acr_values"] == "urn:povu:acr:mfa" and mfa["max_age"] == "300"
        assert mfa["audience"] == "povu-erp-api"

        panel.plan_button.click()  # reuses the MFA sign-in: no second browser
        _wait(qt_app, lambda: panel.plan_button.isEnabled())
        assert len(idp.seen_queries) == 1 and erp.device_ids[-1] == DEVICE

        view.sign_out()  # the ERP token was this person's: the next plan signs in again
        assert panel._token is None
        _wait(qt_app, lambda: [r["token"] for r in idp.revocations] == ["rt-1"])  # at the IdP too
        panel.plan_button.click()
        _wait(qt_app, lambda: panel.plan_button.isEnabled())
        assert len(idp.seen_queries) == 2 and "acr_values" not in idp.seen_queries[-1]

        stale = panel._session
        panel.forget()
        panel.bridge.planned.emit((stale, None, lambda: "x", ("a", "b", "c")))
        qt_app.processEvents()
        assert panel._token is None  # a forgotten session's answer is dropped
    finally:
        idp.shutdown()
        idp.server_close()
