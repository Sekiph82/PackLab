"""Design library route (PL-0504): server drafts, checkout, conflict-safe saves and releases.

A designer signs in at the company IdP (same server address and issuer as the Warehouse
page, from ``server.json``), sees every item including drafts, checks one out, edits its
note, saves it with the version they loaded, and releases it. When someone else saved first
or holds the checkout, the server refuses and the page says who or which version; "Reload
latest" loads the newer version. The server enforces all of it; the page only shows it.
"""

from __future__ import annotations

import base64
import json
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

from PySide6.QtCore import QObject, QStandardPaths, Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from packlab_core.design_library import RELEASE_METRIC_STATUSES, DesignConflict, DesignLibrary
from packlab_core.desktop_signin import TokenSet, TokenSource, discover, sign_in
from packlab_core.server_sync import PackLabServerClient, ServerError

from .i18n import tr
from .server_settings import load_settings, save_settings
from .warehouse_erp import _emit

METRIC_LABELS = {"DESIGN_NOMINAL": "Design nominal", "METRIC_UNVERIFIED": "Metric unverified"}


class _Bridge(QObject):
    """Worker threads only emit; the GUI thread updates widgets (queued)."""

    done = Signal(object)


class DesignLibraryView(QWidget):
    def __init__(self, data_root: Path | None = None) -> None:
        super().__init__()
        self.setObjectName("packlab.design_library")
        root = data_root or Path(
            QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation)
        )
        self.data_root = Path(root)
        self.library: DesignLibrary | None = None
        self.identity = ""
        self.bridge = _Bridge(self)  # destroyed with the page, on the GUI thread
        self.bridge.done.connect(self._finished)
        self.allow_loopback_http = False  # tests only: a local http IdP and server
        self._items: list[dict[str, Any]] = []
        self._running = 0  # requests in flight
        self._editing: dict[str, Any] | None = None  # the item as loaded into the editor

        settings = load_settings(self.data_root)  # shared with the Warehouse page
        self.server_url = QLineEdit(settings.get("server_url", ""), self)
        self.server_url.setPlaceholderText("https://packlab.example.com")
        self.issuer = QLineEdit(settings.get("issuer", ""), self)
        self.issuer.setPlaceholderText("https://login.example.com/realms/povu")
        self.app_client = settings.get("app_client", "packlab-desktop")
        self.sign_in_button = QPushButton(tr("Sign in"), self)
        self.sign_in_button.clicked.connect(self.start_sign_in)
        self.refresh_button = QPushButton(tr("Refresh list"), self)
        self.refresh_button.clicked.connect(self.refresh)
        self.server_url.setToolTip(tr("Server address"))
        self.issuer.setToolTip(tr("Company sign-in (issuer)"))
        connection = QHBoxLayout()
        connection.addWidget(self.server_url, 1)
        connection.addWidget(self.issuer, 1)
        connection.addWidget(self.sign_in_button)
        connection.addWidget(self.refresh_button)
        self.status_label = QLabel(tr("Not connected."), self)
        self.status_label.setWordWrap(True)

        self.table = QTableWidget(0, 6, self)
        self.table.setObjectName("packlab.design_library.items")
        self.table.setHorizontalHeaderLabels(
            [
                tr("Name"),
                tr("Kind"),
                tr("Version"),
                tr("Draft revision"),
                tr("Released revision"),
                tr("Checked out by"),
            ]
        )
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.itemSelectionChanged.connect(self._selection_changed)

        self.new_kind = QLineEdit(self)
        self.new_kind.setPlaceholderText(tr("Kind (e.g. bottle)"))
        self.new_name = QLineEdit(self)
        self.new_name.setPlaceholderText(tr("Name"))
        self.create_button = QPushButton(tr("New draft"), self)
        self.create_button.clicked.connect(self.create_item)
        create = QHBoxLayout()
        create.addWidget(self.new_kind)
        create.addWidget(self.new_name, 1)
        create.addWidget(self.create_button)

        self.note = QLineEdit(self)
        self.note.setPlaceholderText(tr("Design note for this draft"))
        self.checkout_button = QPushButton(tr("Check out"), self)
        self.checkout_button.clicked.connect(self.checkout)
        self.checkin_button = QPushButton(tr("Check in"), self)
        self.checkin_button.clicked.connect(self.checkin)
        self.save_button = QPushButton(tr("Save draft"), self)
        self.save_button.clicked.connect(self.save)
        self.reload_button = QPushButton(tr("Reload latest"), self)
        self.reload_button.clicked.connect(self.reload_latest)
        self.metric_status = QComboBox(self)
        for status in RELEASE_METRIC_STATUSES:
            self.metric_status.addItem(tr(METRIC_LABELS[status]), status)
        self.release_button = QPushButton(tr("Release"), self)
        self.release_button.clicked.connect(self.release)
        edit = QHBoxLayout()  # two rows: the Turkish labels must fit 1280 px
        for widget in (self.checkout_button, self.checkin_button, self.reload_button):
            edit.addWidget(widget)
        edit.addStretch(1)
        publish = QHBoxLayout()
        for part in (self.save_button, self.metric_status, self.release_button):
            publish.addWidget(part)
        publish.addStretch(1)
        self.message = QLabel("", self)
        self.message.setObjectName("packlab.design_library.message")
        self.message.setWordWrap(True)

        layout = QVBoxLayout(self)
        layout.addLayout(connection)
        layout.addWidget(self.status_label)
        layout.addWidget(self.table, 1)
        layout.addLayout(create)
        layout.addWidget(self.note)
        layout.addLayout(edit)
        layout.addLayout(publish)
        layout.addWidget(self.message)
        self._set_connected(False)

    # --- connection --------------------------------------------------------------------------
    def start_sign_in(self) -> None:
        server, issuer = self.server_url.text().strip(), self.issuer.text().strip()
        if not (server and issuer):
            self.status_label.setText(tr("Enter the server address and the company sign-in."))
            return
        save_settings(self.data_root, {"server_url": server, "issuer": issuer})
        self.sign_in_button.setEnabled(False)
        self.status_label.setText(tr("Signing in: finish in your browser."))
        bridge, loopback, app = self.bridge, self.allow_loopback_http, self.app_client

        def work() -> None:
            # ponytail: the sign-in lives for this session only (not saved); the Warehouse
            # page keeps the saved one, so two pages never rotate the same refresh token
            try:
                endpoints = discover(issuer, allow_loopback_http=loopback)
                tokens = sign_in(endpoints, app)
                source = TokenSource(endpoints, app, tokens)
                _emit(bridge.done, ("signed_in", None, (server, source, _shown_name(tokens))))
            except Exception as error:  # noqa: BLE001 - any failure re-enables Sign in
                _emit(bridge.done, ("signed_in", None, error))

        threading.Thread(target=work, name="packlab-design-signin", daemon=True).start()

    def connect_with(
        self,
        server: str,
        token: Callable[[], str],
        identity: str,
        *,
        allow_loopback_http: bool = False,
    ) -> None:
        """Use the server as ``identity`` (after sign-in; tests pass a fixed token)."""
        try:
            client = PackLabServerClient(
                server, token, allow_loopback_http=allow_loopback_http or self.allow_loopback_http
            )
        except ServerError as error:
            self.status_label.setText(tr("Not connected: {reason}").format(reason=str(error)))
            return
        self.library, self.identity, self._editing = DesignLibrary(client), identity, None
        self._set_connected(True)
        self.status_label.setText(
            tr("Connected as {who}.").format(who=identity) if identity else tr("Connected.")
        )
        self.refresh()

    def _set_connected(self, connected: bool) -> None:
        self.sign_in_button.setEnabled(True)
        self._running = 0
        self._enable_actions(connected)

    def _enable_actions(self, enabled: bool) -> None:
        for button in (
            self.refresh_button,
            self.create_button,
            self.checkout_button,
            self.checkin_button,
            self.save_button,
            self.reload_button,
            self.release_button,
        ):
            button.setEnabled(enabled)

    # --- actions -----------------------------------------------------------------------------
    def refresh(self) -> None:
        self._run("list", lambda lib: lib.items())

    def create_item(self) -> None:
        kind, name = self.new_kind.text().strip(), self.new_name.text().strip()
        if not (kind and name):
            self.message.setText(tr("Enter a kind and a name."))
            return
        self._run("created", lambda lib: lib.create(kind, name, {}))

    def checkout(self) -> None:
        if (item := self._needs_item()) is not None:
            self._run("checked_out", lambda lib: lib.checkout(item["id"]))

    def checkin(self) -> None:
        if (item := self._needs_item()) is not None:
            self._run("checked_in", lambda lib: lib.checkin(item["id"]))

    def save(self) -> None:
        if (item := self._needs_item()) is None:
            return
        payload = {**_head(item).get("payload", {}), "note": self.note.text()}
        assets = list(_head(item).get("assets", []))  # a note edit keeps the draft's files
        version = int(item["version"])  # the version this person loaded: never a newer one
        self._run("saved", lambda lib: lib.save(item["id"], version, payload, assets))

    def release(self) -> None:
        if (item := self._needs_item()) is None:
            return
        version, status = int(item["version"]), str(self.metric_status.currentData())
        self._run("released", lambda lib: lib.release(item["id"], version, status))

    def reload_latest(self) -> None:
        if (item := self._needs_item()) is not None:
            self._run("reloaded", lambda lib: lib.item(item["id"]))

    def _needs_item(self) -> dict[str, Any] | None:
        if self.library is None or self._editing is None:
            self.message.setText(tr("Choose an item first."))
            return None
        if self._editing.get("version") is None:  # the server hides versions from readers
            self.message.setText(tr("Your role can only read released items."))
            return None
        return self._editing

    def _run(self, action: str, call: Callable[[DesignLibrary], Any]) -> None:
        library, bridge = self.library, self.bridge  # never the page: workers hold no widget
        if library is None:
            return
        self._running += 1
        self._enable_actions(False)  # one request at a time: no double click, no double write

        def work() -> None:
            try:
                result: object = call(library)
            except Exception as error:  # noqa: BLE001 - shown to the user
                result = error
            _emit(bridge.done, (action, library, result))

        threading.Thread(target=work, name=f"packlab-design-{action}", daemon=True).start()

    # --- answers (GUI thread) ----------------------------------------------------------------
    def _finished(self, tagged: object) -> None:
        action, library, result = cast(tuple[str, Any, Any], tagged)
        if action == "signed_in":
            if isinstance(result, Exception):
                self.sign_in_button.setEnabled(True)
                self.status_label.setText(
                    tr("Not connected: {reason}").format(
                        reason=str(result) or type(result).__name__
                    )
                )
            else:
                server, source, identity = result
                self.connect_with(server, source, identity)
            return
        if library is not self.library:  # an answer for an earlier connection
            return
        self._running = max(0, self._running - 1)
        if self._running == 0:
            self._enable_actions(True)
        if isinstance(result, DesignConflict):
            self._show_conflict(action, result)
            return
        if isinstance(result, ServerError) and (result.status == 0 or result.status >= 500):
            self.message.setText(
                tr(
                    "The server did not answer ({reason}). Press the same button again: "
                    "a retry is applied only once."
                ).format(reason=result.code)
            )
            return
        if isinstance(result, Exception):
            self.message.setText(tr("The server refused: {reason}").format(reason=str(result)))
            return
        if action == "list":
            self._show_items(cast(list[dict[str, Any]], result))
            return
        if action == "reloaded":
            unsaved = self.note.text()
            self._load_editor(cast(dict[str, Any], result))
            self.message.setText(
                tr("Loaded version {version}. Your unsaved note was: {note}").format(
                    version=result["version"], note=unsaved
                )
            )
        elif action == "released":
            self._load_editor(cast(dict[str, Any], result))
            self.message.setText(
                tr("Released revision {revision}; it can no longer change.").format(
                    revision=result["released_revision"]
                )
            )
        elif action in ("created", "saved"):
            self._load_editor(cast(dict[str, Any], result))
            self.message.setText(
                tr("Saved as version {version}.").format(version=result["version"])
            )
        elif action == "checked_out":
            self.message.setText(tr("Checked out to you."))
        elif action == "checked_in":
            self.message.setText(tr("Checked in."))
        self.refresh()

    def _show_conflict(self, action: str, conflict: DesignConflict) -> None:
        if conflict.holder and action in ("checked_out", "checked_in"):
            text = tr("Not changed: {who} has this item checked out.").format(who=conflict.holder)
        elif conflict.holder:
            text = tr("Not saved: {who} has this item checked out.").format(who=conflict.holder)
        else:
            text = tr(
                "Not saved: someone saved version {version} first. "
                "Press Reload latest, then apply your change again."
            ).format(version=conflict.server_version or "?")
        self.message.setText(text)

    def _show_items(self, items: list[dict[str, Any]]) -> None:
        self._items = items
        editing = None if self._editing is None else self._editing["id"]
        self.table.blockSignals(True)  # a refresh never replaces what is in the editor
        self.table.clearSelection()
        self.table.setRowCount(len(items))
        for row, item in enumerate(items):
            head = item.get("head_revision")
            draft = head if head is not None and head != item.get("released_revision") else None
            values = (
                item.get("name", ""),
                item.get("kind", ""),
                item.get("version"),
                draft,
                item.get("released_revision"),
                item.get("checked_out_by"),
            )
            for column, value in enumerate(values):
                cell = QTableWidgetItem("" if value is None else str(value))
                cell.setData(Qt.ItemDataRole.UserRole, item.get("id"))
                self.table.setItem(row, column, cell)
            if item.get("id") == editing:
                self.table.selectRow(row)
        self.table.blockSignals(False)

    def _selection_changed(self) -> None:
        row = self.table.currentRow()
        cell = self.table.item(row, 0) if row >= 0 else None
        chosen = None if cell is None else cell.data(Qt.ItemDataRole.UserRole)
        item = next((i for i in self._items if i.get("id") == chosen), None)
        if item is not None and (self._editing is None or self._editing["id"] != chosen):
            self._load_editor(item)
            self.message.setText("")

    def _load_editor(self, item: dict[str, Any]) -> None:
        self._editing = item
        self.note.setText(str(_head(item).get("payload", {}).get("note", "")))


def _shown_name(tokens: TokenSet) -> str:
    """The person's name from the ID token, for the status line only: read WITHOUT
    verification and never used for access (the server checks the access token)."""
    try:
        body = (tokens.id_token or "").split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
        return str(claims.get("preferred_username") or claims.get("name") or "")
    except (IndexError, ValueError, TypeError, AttributeError):
        return ""


def _head(item: dict[str, Any]) -> dict[str, Any]:
    revisions = item.get("revisions") or []
    return cast(dict[str, Any], revisions[-1]) if revisions else {}


__all__ = ["DesignLibraryView"]
