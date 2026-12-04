"""Warehouse route (PL-0513): released packaging from the PackLab Server, and observations.

The warehouse signs in at the company IdP (PL-0506, browser + PKCE), then the background
sync (PL-0505) mirrors what the server lets this role see: released revisions only. The
page lists them and records inspection, damage, fit, handling and note observations; each
goes through the sync queue, so it is kept while offline and sent once. ERP stays the
stock, lot, location and dispatch authority; load planning (ERP optimizer) is a later step.
"""

from __future__ import annotations

import base64
import hashlib
import json
import threading
import weakref
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

from PySide6.QtCore import QObject, QStandardPaths, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from packlab_core import secure_store
from packlab_core.desktop_signin import (
    INVALID_GRANT,
    TokenSet,
    TokenSource,
    discover,
    refresh,
    sign_in,
)
from packlab_core.server_sync import PackLabServerClient, ServerError, SyncAgent
from packlab_core.sync_loop import SyncLoop, SyncStatus

from .i18n import tr
from .server_settings import load_settings, save_settings
from .warehouse_erp import ErpPanel, _emit, revoke_later, revoke_token

OBSERVATION_KINDS = {  # server kind -> label ("Fit" alone is the 3D view's fit button)
    "inspection": "Inspection",
    "damage": "Damage",
    "fit": "Fit check",
    "handling": "Handling",
    "note": "Note",
}


class _Bridge(QObject):
    """Sync and sign-in threads only emit; the GUI thread updates widgets (queued)."""

    status = Signal(object)
    signed_in = Signal(object)
    failed = Signal(str)


class WarehouseView(QWidget):
    # PL-0505: the sync state for the main window's status bar ("" = not syncing)
    sync_summary = Signal(str)

    def __init__(self, data_root: Path | None = None) -> None:
        super().__init__()
        self.setObjectName("packlab.warehouse")
        root = data_root or Path(
            QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation)
        )
        self.data_root = Path(root)
        self.loop: SyncLoop | None = None
        self.agent: SyncAgent | None = None
        self.bridge = _Bridge(self)  # destroyed with the page, on the GUI thread
        self.bridge.status.connect(self._show_status)
        self.bridge.signed_in.connect(self._start_sync)
        self.bridge.failed.connect(self._show_failure)

        settings = self._load_settings()
        self.server_url = QLineEdit(settings.get("server_url", ""), self)
        self.server_url.setPlaceholderText("https://packlab.example.com")
        self.issuer = QLineEdit(settings.get("issuer", ""), self)
        self.issuer.setPlaceholderText("https://login.example.com/realms/povu")
        self.app_client = QLineEdit(settings.get("app_client", "packlab-desktop"), self)
        # the server's configured OIDC audience, for IdPs that take it from the request
        # (Auth0); empty: none is sent (Keycloak puts it in the token by client scope)
        self.audience = QLineEdit(settings.get("server_audience", ""), self)
        self.audience.setPlaceholderText(tr("only if your company sign-in needs one"))
        self.sign_in_button = QPushButton(tr("Sign in"), self)
        self.sign_in_button.setObjectName("packlab.warehouse.signin")
        self.sign_in_button.clicked.connect(self.start_sign_in)
        self.sign_out_button = QPushButton(tr("Sign out"), self)
        self.sign_out_button.clicked.connect(self.sign_out)
        self.sign_out_button.setEnabled(False)
        self.sync_button = QPushButton(tr("Sync now"), self)
        self.sync_button.clicked.connect(self._sync_now)
        self.sync_button.setEnabled(False)
        self.status_label = QLabel(tr("Not connected."), self)
        self.status_label.setObjectName("packlab.warehouse.status")
        self.status_label.setWordWrap(True)
        connection = QGroupBox(tr("PackLab Server"), self)
        form = QFormLayout(connection)
        form.addRow(tr("Server address"), self.server_url)
        form.addRow(tr("Company sign-in (issuer)"), self.issuer)
        form.addRow(tr("Desktop app id"), self.app_client)
        form.addRow(tr("Server audience"), self.audience)
        buttons = QHBoxLayout()
        buttons.addWidget(self.sign_in_button)
        buttons.addWidget(self.sync_button)
        buttons.addWidget(self.sign_out_button)
        buttons.addStretch(1)
        form.addRow(buttons)
        form.addRow(self.status_label)

        self.table = QTableWidget(0, 4, self)
        self.table.setObjectName("packlab.warehouse.items")
        self.table.setHorizontalHeaderLabels(
            [tr("Name"), tr("Kind"), tr("Released revision"), tr("Observations")]
        )
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.kind = QComboBox(self)
        for kind, label in OBSERVATION_KINDS.items():
            self.kind.addItem(tr(label), kind)
        self.note = QLineEdit(self)
        self.note.setPlaceholderText(tr("What was seen (e.g. 3 cases crushed on layer 4)"))
        self.record_button = QPushButton(tr("Record observation"), self)
        self.record_button.setObjectName("packlab.warehouse.record")
        self.record_button.clicked.connect(self.record_observation)
        self.record_button.setEnabled(False)
        observe = QHBoxLayout()
        observe.addWidget(self.kind)
        observe.addWidget(self.note, 1)
        observe.addWidget(self.record_button)
        self.message = QLabel("", self)
        self.message.setWordWrap(True)

        layout = QVBoxLayout(self)
        layout.addWidget(connection)
        layout.addWidget(QLabel(tr("Released packaging (read-only)"), self))
        layout.addWidget(self.table, 1)
        layout.addLayout(observe)
        layout.addWidget(self.message)
        # background threads and the ERP panel reach the page only through this weak proxy:
        # a thread must never hold the last reference and free a Qt widget off the GUI thread
        me = self._me = weakref.proxy(self)
        self.erp = ErpPanel(
            lambda: me._erp_settings(),
            lambda k, v: me._save_settings({k: v}),
            lambda: me._selected_item(),
            self,
        )
        layout.addWidget(self.erp)
        self._items: list[dict[str, Any]] = []
        self._closed = False
        self.allow_loopback_http = False  # tests only: a local http IdP and server
        self._signed_token: object = None  # the current sign-in, revoked on Sign out
        self._session = 0  # a token source saves only while its session is the current one
        # check-and-save, bump-and-delete are each atomic: Sign out can never be undone
        self._session_lock = threading.Lock()
        if secure_store.load(self._signin_path()) is not None:
            QTimer.singleShot(0, self.resume_sign_in)  # a saved sign-in: no browser needed

    # --- connection --------------------------------------------------------------------------
    def start_sign_in(self) -> None:
        server, issuer, app = (
            w.text().strip() for w in (self.server_url, self.issuer, self.app_client)
        )
        if not (server and issuer and app):
            self._show_failure(tr("Enter the server address, the company sign-in and the app id."))
            return
        audience = self.audience.text().strip()
        self._save_settings(
            {"server_url": server, "issuer": issuer, "app_client": app, "server_audience": audience}
        )
        # maybe another person: the previous sign-ins are revoked first, in order, so a
        # grant-wide revocation can never cancel the new sign-in
        previous = [self.erp.forget(revoke=False), self._signed_token]
        if self._signed_token is not None or self.loop is not None:
            self._end_session()  # the current sign-in ends here, also if the new one fails
        self.sign_in_button.setEnabled(False)
        self.status_label.setText(tr("Signing in: finish in your browser."))

        me, bridge, loopback = self._me, self.bridge, self.allow_loopback_http

        def work() -> None:
            for old in previous:
                revoke_token(old)
            try:
                endpoints = discover(issuer, allow_loopback_http=loopback)
                tokens = sign_in(endpoints, app, audience=audience or None)
                identity = f"{endpoints.issuer}|{_subject(tokens.access_token)}"
                source = me._token_source(server, endpoints, app, identity, tokens)
                _emit(bridge.signed_in, (server, source, identity))
            except Exception as error:  # noqa: BLE001 - any failure re-enables Sign in
                _emit(bridge.failed, str(error) or type(error).__name__)

        threading.Thread(target=work, name="packlab-signin", daemon=True).start()

    def resume_sign_in(self) -> None:
        """Sign in again from the refresh token saved for this Windows user (DPAPI)."""
        saved = secure_store.load(self._signin_path())
        if saved is None:
            return
        self.sign_in_button.setEnabled(False)
        self.status_label.setText(tr("Resuming your sign-in..."))

        me, bridge, loopback = self._me, self.bridge, self.allow_loopback_http
        signin_path, lock = self._signin_path(), self._session_lock
        with lock:
            session = self._session  # a sign-in started meanwhile is never deleted

        def work() -> None:
            try:
                endpoints = discover(str(saved["issuer"]), allow_loopback_http=loopback)
                app, identity = str(saved["app_client"]), str(saved["identity"])
                old = TokenSet("", 0.0, str(saved["refresh_token"]))
                tokens = refresh(endpoints, app, old)
                server = str(saved["server_url"])
                source = me._token_source(server, endpoints, app, identity, tokens)
                _emit(bridge.signed_in, (server, source, identity))
            except Exception as error:  # noqa: BLE001 - any failure: sign in again
                if str(error) == INVALID_GRANT:  # refused for good: never retried
                    with lock:
                        try:
                            current = me._session
                        except ReferenceError:  # the page is gone
                            current = None
                        if current == session:
                            secure_store.delete(signin_path)
                # unreachable or failing IdP (offline start): the saved sign-in stays
                _emit(
                    bridge.failed,
                    tr("saved sign-in expired: sign in again ({e})").format(
                        e=str(error) or type(error).__name__
                    ),
                )

        threading.Thread(target=work, name="packlab-resume", daemon=True).start()

    def sign_out(self) -> None:
        """Stop syncing and forget the saved sign-in on this computer and at the IdP."""
        signed = self._signed_token
        self._end_session()
        revoke_later(signed)  # sign out at the IdP too (RFC 7009)
        self.erp.forget()  # the ERP token was this person's too
        self.sign_in_button.setEnabled(True)
        self.status_label.setText(tr("Signed out."))

    def _end_session(self) -> None:
        """End the current sign-in on this computer (the IdP is the caller's part)."""
        with self._session_lock:  # a save in progress finishes first, then is deleted
            self._session += 1  # a sync pass still finishing can no longer save
            secure_store.delete(self._signin_path())
        self.close_sync()
        self.agent = None
        self.sync_summary.emit("")
        self._signed_token = None
        self.reload()
        self.sign_out_button.setEnabled(False)
        self.sync_button.setEnabled(False)
        self.record_button.setEnabled(False)

    def _new_session(self) -> int:
        with self._session_lock:
            self._session += 1
            return self._session

    def _token_source(
        self, server: str, endpoints: Any, app: str, identity: str, tokens: TokenSet
    ) -> TokenSource:
        session, me = self._new_session(), self._me
        lock, signin_path = self._session_lock, self._signin_path()

        def keep(fresh: TokenSet) -> None:
            # a late refresh of an older sign-in (after Sign out, or another person signed in)
            # must never write the saved sign-in again
            with lock:
                try:
                    current = me._session
                except ReferenceError:  # the page is gone
                    return
                if session != current:
                    return
                if not fresh.refresh_token:  # none, or the IdP refused it (invalid_grant)
                    secure_store.delete(signin_path)
                    return
                secure_store.save(
                    signin_path,
                    {
                        "server_url": server,
                        "issuer": endpoints.issuer,
                        "app_client": app,
                        "identity": identity,
                        "refresh_token": fresh.refresh_token,
                    },
                )

        keep(tokens)  # saved encrypted for this Windows user only; never plain text
        return TokenSource(endpoints, app, tokens, on_refresh=keep)

    def connect_with(
        self,
        server: str,
        token: Callable[[], str],
        identity: str,
        *,
        allow_loopback_http: bool = False,
    ) -> None:
        """Start syncing as ``identity`` (after sign-in; tests pass a fixed token)."""
        self._start_sync((server, token, identity), allow_loopback_http=allow_loopback_http)

    def _start_sync(self, signed: object, *, allow_loopback_http: bool = False) -> None:
        if self._closed:  # a sign-in that finished after the window closed
            return
        server, token, identity = cast(tuple[str, Callable[[], str], str], signed)
        try:
            client = PackLabServerClient(
                server, token, allow_loopback_http=allow_loopback_http or self.allow_loopback_http
            )
        except ServerError as error:
            self._show_failure(str(error))
            return
        self.close_sync()
        self._signed_token = token
        # One cache per server AND person: another person's cache, queue or role-visible
        # items are never shown to, or sent as, the next one.
        key = hashlib.sha256(f"{client.base_url}\n{identity}".encode()).hexdigest()[:24]
        self.agent = SyncAgent(client, self.data_root / "sync" / key)
        loop = SyncLoop(self.agent)
        bridge = self.bridge
        loop.on_status = lambda status, sender=loop: _emit(bridge.status, (sender, status))
        self.loop = loop
        self.loop.start()
        self.sync_button.setEnabled(True)
        self.sign_out_button.setEnabled(True)
        self.record_button.setEnabled(True)
        self.sign_in_button.setEnabled(True)
        self.status_label.setText(tr("Connected: syncing."))
        self.sync_summary.emit(tr("Connected: syncing."))
        self.reload()

    def disconnect_sync(self) -> bool:
        """Stop the background sync and wait; True when it has ended."""
        loop, self.loop = self.loop, None
        return True if loop is None else loop.stop()

    def close_sync(self) -> None:
        """Stop the background sync without blocking the window. Its cache is per person,
        so a pass still finishing only completes that person's own queue."""
        loop, self.loop = self.loop, None
        if loop is not None:
            threading.Thread(target=loop.stop, name="packlab-sync-stop", daemon=True).start()

    def mark_closed(self) -> None:
        self._closed = True
        self.close_sync()

    def _sync_now(self) -> None:
        if self.loop is not None:
            self.loop.sync_now()

    # --- data ------------------------------------------------------------------------------
    def reload(self) -> None:
        selected = self._selected_id()
        try:
            cached = [] if self.agent is None else self.agent.cached_items()
        except (OSError, ValueError):  # the sync thread replaced a file meanwhile: next time
            return
        self._items = [i for i in cached if i.get("released_revision") is not None]
        self.table.clearSelection()  # re-selected below only if the same item is still there
        self.table.setCurrentCell(-1, -1)
        self.table.setRowCount(len(self._items))
        for row, item in enumerate(self._items):
            values = (
                str(item.get("name", "")),
                str(item.get("kind", "")),
                str(item["released_revision"]),
                str(len(item.get("observations") or [])),
            )
            for column, value in enumerate(values):
                cell = QTableWidgetItem(value)
                cell.setData(Qt.ItemDataRole.UserRole, item.get("id"))
                self.table.setItem(row, column, cell)
            if item.get("id") == selected:
                self.table.selectRow(row)  # the selection follows the item, not the row

    def _selected_id(self) -> str | None:
        cell = self.table.item(self.table.currentRow(), 0) if self.table.currentRow() >= 0 else None
        return None if cell is None else cell.data(Qt.ItemDataRole.UserRole)

    def record_observation(self) -> None:
        chosen = self._selected_id()
        text = self.note.text().strip()
        item = next((i for i in self._items if i.get("id") == chosen), None)
        if self.agent is None or item is None:
            self.message.setText(tr("Choose a released item first."))
            return
        if not text:
            self.message.setText(tr("Write what was seen."))
            return
        self.agent.enqueue(
            "POST",
            f"/v1/items/{item['id']}/observations",
            {"revision": item["released_revision"], "kind": self.kind.currentData(), "text": text},
        )
        self.note.clear()
        self.message.setText(tr("Observation saved; it is sent with the next sync."))
        self._sync_now()

    # --- status ------------------------------------------------------------------------------
    def _show_status(self, tagged: object) -> None:
        sender, status = cast(tuple[SyncLoop, SyncStatus], tagged)
        if sender is not self.loop:  # a late update from a loop already being stopped
            return
        error = status.last_error
        auth = ("no_packlab_role", "unknown_signing_key", "service_client_used_by_another_subject")
        if error == "SignInError" or "token" in error or error in auth:
            # the sign-in expired or was refused: syncing cannot go on until a new one
            self.close_sync()
            self.sign_in_button.setEnabled(True)
            self.status_label.setText(tr("Sign-in expired or refused: sign in again."))
            self.sync_summary.emit(tr("Sign-in expired or refused: sign in again."))
            return
        if status.online:
            text = tr("Online.")
        elif status.last_error == "sync_busy":
            text = tr("Another sync is running.")
        else:
            text = tr("Offline: changes wait and are sent when the server is back.")
        if status.waiting:
            text += " " + tr("{count} waiting.").format(count=status.waiting)
        if status.failed:
            text += " " + tr("{count} refused by the server.").format(count=status.failed)
        self.status_label.setText(text)
        self.sync_summary.emit(text)
        self.reload()

    def _show_failure(self, text: str) -> None:
        self.sign_in_button.setEnabled(True)
        self.status_label.setText(tr("Not connected: {reason}").format(reason=text))

    # --- settings ----------------------------------------------------------------------------
    def _signin_path(self) -> Path:
        return self.data_root / "signin.dpapi"

    def _load_settings(self) -> dict[str, str]:
        return load_settings(self.data_root)

    def _save_settings(self, values: dict[str, str]) -> None:
        save_settings(self.data_root, values)  # merged: keeps the ERP settings too

    def _erp_settings(self) -> dict[str, str]:
        typed = {"issuer": self.issuer.text().strip(), "app_client": self.app_client.text().strip()}
        return {**self._load_settings(), **{k: v for k, v in typed.items() if v}}

    def _selected_item(self) -> dict[str, Any] | None:
        chosen = self._selected_id()
        return next((i for i in self._items if i.get("id") == chosen), None)


def _subject(access_token: str) -> str:
    """The token's ``sub``, read WITHOUT verification: only to pick this person's cache
    folder (the server verifies the token). A token that is not a JWT names itself by hash."""
    try:
        body = access_token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
        return str(claims["sub"])
    except (IndexError, ValueError, KeyError, TypeError):
        return hashlib.sha256(access_token.encode()).hexdigest()[:16]


__all__ = ["OBSERVATION_KINDS", "WarehouseView"]
