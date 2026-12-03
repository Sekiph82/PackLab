"""PL-0513: the Warehouse page against a real local PackLab Server (static warehouse token)."""

# ruff: noqa: F811 - pytest fixture "base" is imported and used as an argument

from __future__ import annotations

import time
from pathlib import Path

import pytest
from tests.server.test_server_api import Client, base  # noqa: F401 - fixture

from packlab_studio.app import create_application
from packlab_studio.warehouse_view import WarehouseView


@pytest.fixture()
def qt_app(monkeypatch):  # noqa: ANN201
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    return create_application(["packlab-warehouse-test"])


def _wait(app, condition, seconds: float = 15.0) -> None:  # noqa: ANN001
    deadline = time.monotonic() + seconds
    while not condition() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.05)
    assert condition()


def test_warehouse_sees_released_packaging_and_records_an_observation(
    qt_app,
    base: str,
    tmp_path: Path,  # noqa: ANN001
) -> None:
    design = Client(base, "design-token")
    item = design.call(
        "POST",
        "/v1/items",
        {"kind": "shipping_case", "name": "Case 12x", "payload": {}, "assets": []},
    )[1]
    design.call(
        "POST", "/v1/items", {"kind": "label", "name": "Draft only", "payload": {}, "assets": []}
    )
    design.call(
        "POST",
        f"/v1/items/{item['id']}/release",
        {"expected_version": item["version"], "metric_status": "DESIGN_NOMINAL"},
    )
    view = WarehouseView(tmp_path)
    try:
        view.connect_with(base, lambda: "wh-token", "wally", allow_loopback_http=True)
        _wait(qt_app, lambda: view.table.rowCount() == 1)  # the draft stays invisible
        assert view.table.item(0, 0).text() == "Case 12x"
        view.table.selectRow(0)
        view.kind.setCurrentIndex(view.kind.findData("damage"))
        view.note.setText("3 cases crushed on layer 4")
        view.record_button.click()
        _wait(
            qt_app,
            lambda: (
                len(design.call("GET", f"/v1/items/{item['id']}", key=None)[1]["observations"]) == 1
            ),
        )
        seen = design.call("GET", f"/v1/items/{item['id']}", key=None)[1]["observations"][0]
        assert seen["kind"] == "damage" and seen["text"] == "3 cases crushed on layer 4"
        _wait(
            qt_app,
            lambda: view.table.item(0, 3) is not None and view.table.item(0, 3).text() == "1",
        )
        assert "Online" in view.status_label.text()
    finally:
        assert view.disconnect_sync()
    # another person on the same page: a separate cache, never the warehouse's queue or items
    other = WarehouseView(tmp_path)
    try:
        other.connect_with(base, lambda: "design-token", "dee", allow_loopback_http=True)
        assert other.agent is not None and other.agent.root != view.agent.root  # type: ignore[union-attr]
        _wait(qt_app, lambda: other.table.rowCount() == 1)  # released only, even for design
    finally:
        assert other.disconnect_sync()


def test_sign_in_needs_the_three_fields(qt_app, tmp_path: Path) -> None:  # noqa: ANN001
    view = WarehouseView(tmp_path)
    view.server_url.setText("")
    view.start_sign_in()
    assert "Enter the server address" in view.status_label.text()
    view.record_observation()  # not connected: nothing to record
    assert "Choose a released item" in view.message.text()


def test_an_expired_sign_in_asks_to_sign_in_again_and_a_late_one_is_ignored(
    qt_app,
    base: str,
    tmp_path: Path,  # noqa: ANN001
) -> None:
    view = WarehouseView(tmp_path)
    view.connect_with(base, lambda: "expired-token", "wally", allow_loopback_http=True)
    _wait(qt_app, lambda: "sign in again" in view.status_label.text())
    assert view.loop is None and view.sign_in_button.isEnabled()
    view.mark_closed()
    view.connect_with(base, lambda: "wh-token", "wally", allow_loopback_http=True)
    assert view.loop is None  # the window is gone: no sync starts


def test_a_vanished_selection_is_cleared_and_stale_loops_are_ignored(
    qt_app,
    base: str,
    tmp_path: Path,  # noqa: ANN001
) -> None:
    """Review V02 LOW-1/LOW-2."""
    from packlab_core.sync_loop import SyncStatus

    view = WarehouseView(tmp_path)
    view.agent = type(
        "A",
        (),
        {
            "cached_items": lambda self: [
                {"id": "a", "name": "A", "released_revision": 1},
                {"id": "b", "name": "B", "released_revision": 1},
            ]
        },
    )()
    view.reload()
    view.table.selectRow(0)
    assert view._selected_id() == "a"
    view.agent = type(
        "A", (), {"cached_items": lambda self: [{"id": "b", "name": "B", "released_revision": 1}]}
    )()
    view.reload()
    assert view._selected_id() is None  # never silently moved to "b"
    before = view.status_label.text()
    view._show_status((object(), SyncStatus(last_error="invalid_token")))  # not the current loop
    assert view.status_label.text() == before


def test_a_saved_sign_in_resumes_and_sign_out_forgets_it(qt_app, base: str, tmp_path: Path) -> None:  # noqa: ANN001
    """PL-0506: the refresh token is kept with DPAPI for this Windows user; resume refreshes it."""
    import threading

    from tests.core.test_desktop_signin import MockIdp

    from packlab_core import secure_store

    if not secure_store.available():
        pytest.skip("Windows DPAPI only")
    idp = MockIdp()
    threading.Thread(target=idp.serve_forever, daemon=True).start()
    views: list[WarehouseView] = []
    try:
        path = tmp_path / "signin.dpapi"
        secure_store.save(
            path,
            {
                "server_url": base,
                "issuer": idp.issuer,
                "app_client": "packlab-desktop",
                "identity": "idp|wally",
                "refresh_token": "rt-1",
            },
        )
        view = WarehouseView(tmp_path)
        views.append(view)
        view.allow_loopback_http = True
        _wait(qt_app, lambda: idp.refreshes == 1 and view.agent is not None)
        assert secure_store.load(path)["refresh_token"] == "rt-1"  # kept (the IdP did not rotate)
        view.sign_out()
        assert secure_store.load(path) is None and view.loop is None
        _wait(qt_app, lambda: [r["token"] for r in idp.revocations] == ["rt-1"])  # RFC 7009
        # a saved refresh token the IdP no longer accepts is dropped
        secure_store.save(
            path,
            {
                "server_url": base,
                "issuer": idp.issuer,
                "app_client": "packlab-desktop",
                "identity": "idp|wally",
                "refresh_token": "revoked",
            },
        )
        stale = WarehouseView(tmp_path)
        views.append(stale)
        stale.allow_loopback_http = True
        _wait(qt_app, lambda: secure_store.load(path) is None)
        _wait(qt_app, lambda: "sign in again" in stale.status_label.text())
    finally:
        for page in views:  # no background sync may outlive the test (Qt aborts otherwise)
            page.mark_closed()
            page.disconnect_sync()
        qt_app.processEvents()
        idp.shutdown()
        idp.server_close()


def test_a_late_refresh_after_sign_out_never_saves_again(qt_app, tmp_path: Path) -> None:  # noqa: ANN001
    """Review M-1: Sign out wins over a sync pass that refreshes the token meanwhile."""
    from packlab_core import secure_store
    from packlab_core.desktop_signin import IdpEndpoints, TokenSet

    if not secure_store.available():
        pytest.skip("Windows DPAPI only")
    view = WarehouseView(tmp_path)
    endpoints = IdpEndpoints(
        "https://idp.example", "https://idp.example/a", "https://idp.example/t"
    )
    source = view._token_source(
        "https://srv.example", endpoints, "app", "idp|x", TokenSet("a", 9e9, "rt-1")
    )
    path = tmp_path / "signin.dpapi"
    assert secure_store.load(path)["refresh_token"] == "rt-1"
    source.on_refresh(TokenSet("b", 9e9, "rt-2"))  # rotation while signed in: kept
    assert secure_store.load(path)["refresh_token"] == "rt-2"
    view.sign_out()
    source.on_refresh(TokenSet("c", 9e9, "rt-3"))  # a late refresh after Sign out
    assert secure_store.load(path) is None


def test_sign_out_during_a_save_still_ends_signed_out(qt_app, tmp_path: Path, monkeypatch) -> None:  # noqa: ANN001
    """Review V02 N-1: Sign out arriving while a refresh is being saved still wins."""
    import threading

    from packlab_core import secure_store
    from packlab_core.desktop_signin import IdpEndpoints, TokenSet

    if not secure_store.available():
        pytest.skip("Windows DPAPI only")
    view = WarehouseView(tmp_path)
    endpoints = IdpEndpoints(
        "https://idp.example", "https://idp.example/a", "https://idp.example/t"
    )
    source = view._token_source(
        "https://srv.example", endpoints, "app", "idp|x", TokenSet("a", 9e9, "rt-1")
    )
    real_save = secure_store.save
    saving, release = threading.Event(), threading.Event()

    def slow_save(path, value):  # noqa: ANN001, ANN202
        saving.set()
        release.wait(5)  # Sign out is pressed while the file is being written
        return real_save(path, value)

    monkeypatch.setattr(secure_store, "save", slow_save)
    refresher = threading.Thread(target=source.on_refresh, args=(TokenSet("b", 9e9, "rt-2"),))
    refresher.start()
    assert saving.wait(5)
    signer = threading.Thread(target=view.sign_out)
    signer.start()
    release.set()
    refresher.join(5)
    signer.join(5)
    assert secure_store.load(tmp_path / "signin.dpapi") is None


def test_a_new_sign_in_first_revokes_the_previous_ones_in_order(
    qt_app,
    tmp_path: Path,
    monkeypatch,  # noqa: ANN001
) -> None:
    """Review PR #106: the previous PackLab and ERP sign-ins are revoked BEFORE the new
    sign-in starts, so a grant-wide revocation at the IdP can never cancel the new one."""
    import threading

    from tests.core.test_desktop_signin import MockIdp

    from packlab_core.desktop_signin import SignInError, TokenSet, TokenSource, discover
    from packlab_studio import warehouse_view

    idp = MockIdp()
    threading.Thread(target=idp.serve_forever, daemon=True).start()
    try:
        endpoints = discover(idp.issuer, allow_loopback_http=True)
        view = WarehouseView(tmp_path)
        view._signed_token = TokenSource(endpoints, "app", TokenSet("a", 9e9, "rt-old"))
        view.erp.use_token(TokenSource(endpoints, "app", TokenSet("b", 9e9, "rt-erp")))
        revoked_before_sign_in: list[int] = []

        def no_sign_in(*_args: object, **_kwargs: object) -> None:
            revoked_before_sign_in.append(len(idp.revocations))
            raise SignInError("test_stops_here")

        monkeypatch.setattr(warehouse_view, "discover", no_sign_in)
        view.server_url.setText("https://pl.example")
        view.issuer.setText(idp.issuer)
        view.start_sign_in()
        _wait(qt_app, lambda: "test_stops_here" in view.status_label.text())
        assert [r["token"] for r in idp.revocations] == ["rt-erp", "rt-old"]
        assert revoked_before_sign_in == [2]
        assert view.erp._token is None and view._signed_token is None
        # the failed new sign-in leaves no half-alive old session behind
        assert not view.sign_out_button.isEnabled() and view.loop is None
    finally:
        idp.shutdown()
        idp.server_close()


def test_the_server_audience_setting_reaches_the_idp_only_when_set(
    qt_app,
    tmp_path: Path,
    monkeypatch,  # noqa: ANN001
) -> None:
    """Auth0-style IdPs need the server's audience in the request; Keycloak (scopes) none."""
    from packlab_core.desktop_signin import IdpEndpoints, SignInError
    from packlab_studio import warehouse_view
    from packlab_studio.server_settings import load_settings

    sent: list[object] = []

    def fake_sign_in(_endpoints: object, _app: str, **kwargs: object) -> None:
        sent.append(kwargs.get("audience"))
        raise SignInError("test_stops_here")

    endpoints = IdpEndpoints(
        "https://idp.example", "https://idp.example/a", "https://idp.example/t"
    )
    monkeypatch.setattr(warehouse_view, "discover", lambda *_a, **_k: endpoints)
    monkeypatch.setattr(warehouse_view, "sign_in", fake_sign_in)
    view = WarehouseView(tmp_path)
    view.server_url.setText("https://pl.example")
    view.issuer.setText("https://idp.example")
    view.audience.setText(" packlab-server-api ")
    view.start_sign_in()
    _wait(qt_app, lambda: "test_stops_here" in view.status_label.text())
    assert load_settings(tmp_path)["server_audience"] == "packlab-server-api"
    assert WarehouseView(tmp_path).audience.text() == "packlab-server-api"  # kept
    view.audience.setText("")
    view.status_label.setText("")
    view.start_sign_in()
    _wait(qt_app, lambda: "test_stops_here" in view.status_label.text())
    assert sent == ["packlab-server-api", None]


def test_a_refused_refresh_forgets_the_saved_sign_in_and_asks_again(
    qt_app,
    base: str,
    tmp_path: Path,  # noqa: ANN001
) -> None:
    """invalid_grant while syncing: the DPAPI refresh token is dropped, the page asks to sign
    in again and the IdP is not asked in a loop; an IdP that is down keeps it."""
    import threading

    from tests.core.test_desktop_signin import MockIdp

    from packlab_core import secure_store
    from packlab_core.desktop_signin import SignInError, TokenSet, discover

    if not secure_store.available():
        pytest.skip("Windows DPAPI only")
    idp = MockIdp()
    threading.Thread(target=idp.serve_forever, daemon=True).start()
    views: list[WarehouseView] = []
    path = tmp_path / "signin.dpapi"
    try:
        endpoints = discover(idp.issuer, allow_loopback_http=True)
        view = WarehouseView(tmp_path)
        views.append(view)
        source = view._token_source(
            base, endpoints, "packlab-desktop", "idp|wally", TokenSet("old", 0.0, "revoked")
        )
        assert secure_store.load(path)["refresh_token"] == "revoked"
        view.connect_with(base, source, "idp|wally", allow_loopback_http=True)
        _wait(qt_app, lambda: "sign in again" in view.status_label.text())
        assert secure_store.load(path) is None and view.loop is None
        assert view.sign_in_button.isEnabled()
        posts = idp.token_posts
        with pytest.raises(SignInError, match="signin_required"):
            source()
        assert idp.token_posts == posts  # no silent refresh loop

        # an IdP that is down at start (503): the saved sign-in is kept for next time
        saved = {
            "server_url": base,
            "issuer": idp.issuer,
            "app_client": "packlab-desktop",
            "identity": "idp|wally",
            "refresh_token": "rt-1",
        }
        secure_store.save(path, saved)
        idp.refresh_status = 503
        down = WarehouseView(tmp_path)
        views.append(down)
        down.allow_loopback_http = True
        _wait(qt_app, lambda: "sign in again" in down.status_label.text())
        assert secure_store.load(path) == saved
    finally:
        for page in views:
            page.mark_closed()
            page.disconnect_sync()
        qt_app.processEvents()
        idp.shutdown()
        idp.server_close()


def test_an_old_sign_ins_refusal_never_deletes_a_newer_saved_sign_in(
    qt_app,
    tmp_path: Path,
    monkeypatch,  # noqa: ANN001
) -> None:
    """Review V01 F2/F3: invalid_grant of an older session (a late token source, or a resume
    that loses the race to a new sign-in) leaves the newer saved sign-in alone."""
    import threading

    from packlab_core import secure_store
    from packlab_core.desktop_signin import INVALID_GRANT, IdpEndpoints, SignInError, TokenSet
    from packlab_studio import warehouse_view

    if not secure_store.available():
        pytest.skip("Windows DPAPI only")
    path = tmp_path / "signin.dpapi"
    endpoints = IdpEndpoints(
        "https://idp.example", "https://idp.example/a", "https://idp.example/t"
    )
    view = WarehouseView(tmp_path)
    old = view._token_source(
        "https://srv.example", endpoints, "app", "idp|a", TokenSet("a", 9e9, "rt-a")
    )
    view._end_session()
    view._token_source("https://srv.example", endpoints, "app", "idp|b", TokenSet("b", 9e9, "rt-b"))
    old.on_refresh(TokenSet("a", 9e9, None))  # F2: the old session's invalid_grant
    assert secure_store.load(path)["refresh_token"] == "rt-b"

    # F3: a resume whose refresh is refused after a new sign-in was saved meanwhile
    refreshing, release = threading.Event(), threading.Event()

    def refused_refresh(*_args: object, **_kwargs: object) -> None:
        refreshing.set()
        release.wait(5)
        raise SignInError(INVALID_GRANT)

    monkeypatch.setattr(warehouse_view, "discover", lambda *_a, **_k: endpoints)
    monkeypatch.setattr(warehouse_view, "refresh", refused_refresh)
    resumed = WarehouseView(tmp_path)  # the saved rt-b: resumes on the next event loop turn
    _wait(qt_app, refreshing.is_set)
    resumed._token_source(
        "https://srv.example", endpoints, "app", "idp|c", TokenSet("c", 9e9, "rt-c")
    )
    release.set()
    _wait(qt_app, lambda: "sign in again" in resumed.status_label.text())
    assert secure_store.load(path)["refresh_token"] == "rt-c"
