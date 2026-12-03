"""Warehouse route (PL-0513): released packaging from the PackLab Server, and observations.

The warehouse signs in at the company IdP (PL-0506, browser + PKCE), then the background
sync (PL-0505) mirrors what the server lets this role see: released revisions only. The
page lists them and records inspection, damage, fit, handling and note observations; each
goes through the sync queue, so it is kept while offline and sent once. ERP stays the
stock, lot, location and dispatch authority; load planning (ERP optimizer) is a later step.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

from PySide6.QtCore import QObject, QStandardPaths, Signal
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

from packlab_core.desktop_signin import SignInError, TokenSource, discover, sign_in
from packlab_core.server_sync import PackLabServerClient, ServerError, SyncAgent
from packlab_core.sync_loop import SyncLoop, SyncStatus

from .i18n import tr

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
    def __init__(self, data_root: Path | None = None) -> None:
        super().__init__()
        self.setObjectName("packlab.warehouse")
        root = data_root or Path(
            QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation)
        )
        self.data_root = Path(root)
        self.loop: SyncLoop | None = None
        self.agent: SyncAgent | None = None
        self.bridge = _Bridge()
        self.bridge.status.connect(self._show_status)
        self.bridge.signed_in.connect(self._start_sync)
        self.bridge.failed.connect(self._show_failure)

        settings = self._load_settings()
        self.server_url = QLineEdit(settings.get("server_url", ""), self)
        self.server_url.setPlaceholderText("https://packlab.example.com")
        self.issuer = QLineEdit(settings.get("issuer", ""), self)
        self.issuer.setPlaceholderText("https://login.example.com/realms/povu")
        self.app_client = QLineEdit(settings.get("app_client", "packlab-desktop"), self)
        self.sign_in_button = QPushButton(tr("Sign in"), self)
        self.sign_in_button.setObjectName("packlab.warehouse.signin")
        self.sign_in_button.clicked.connect(self.start_sign_in)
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
        buttons = QHBoxLayout()
        buttons.addWidget(self.sign_in_button)
        buttons.addWidget(self.sync_button)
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
        self._items: list[dict[str, Any]] = []

    # --- connection --------------------------------------------------------------------------
    def start_sign_in(self) -> None:
        server, issuer, app = (
            w.text().strip() for w in (self.server_url, self.issuer, self.app_client)
        )
        if not (server and issuer and app):
            self._show_failure(tr("Enter the server address, the company sign-in and the app id."))
            return
        self._save_settings({"server_url": server, "issuer": issuer, "app_client": app})
        self.sign_in_button.setEnabled(False)
        self.status_label.setText(tr("Signing in: finish in your browser."))

        def work() -> None:
            try:
                endpoints = discover(issuer)
                tokens = sign_in(endpoints, app)
                self.bridge.signed_in.emit((server, TokenSource(endpoints, app, tokens)))
            except (SignInError, ServerError) as error:
                self.bridge.failed.emit(str(error))

        threading.Thread(target=work, name="packlab-signin", daemon=True).start()

    def connect_with(
        self, server: str, token: Callable[[], str], *, allow_loopback_http: bool = False
    ) -> None:
        """Start syncing with a token source (after sign-in; tests pass a fixed token)."""
        self._start_sync((server, token), allow_loopback_http=allow_loopback_http)

    def _start_sync(self, signed: object, *, allow_loopback_http: bool = False) -> None:
        server, token = cast(tuple[str, Callable[[], str]], signed)
        try:
            client = PackLabServerClient(server, token, allow_loopback_http=allow_loopback_http)
        except ServerError as error:
            self._show_failure(str(error))
            return
        self.disconnect_sync()
        host = "".join(c if c.isalnum() else "_" for c in client.base_url)[:80]
        self.agent = SyncAgent(client, self.data_root / "sync" / host)
        self.loop = SyncLoop(self.agent, on_status=self.bridge.status.emit)
        self.loop.start()
        self.sync_button.setEnabled(True)
        self.record_button.setEnabled(True)
        self.sign_in_button.setEnabled(True)
        self.status_label.setText(tr("Connected: syncing."))
        self.reload()

    def disconnect_sync(self) -> bool:
        """Stop the background sync; True when it has ended (the cache folder is free)."""
        loop, self.loop = self.loop, None
        return True if loop is None else loop.stop()

    def _sync_now(self) -> None:
        if self.loop is not None:
            self.loop.sync_now()

    # --- data ------------------------------------------------------------------------------
    def reload(self) -> None:
        self._items = [] if self.agent is None else self.agent.cached_items()
        self.table.setRowCount(len(self._items))
        for row, item in enumerate(self._items):
            values = (
                item.get("name", ""),
                item.get("kind", ""),
                str(item.get("released_revision", "")),
                str(len(item.get("observations", []))),
            )
            for column, value in enumerate(values):
                self.table.setItem(row, column, QTableWidgetItem(value))

    def record_observation(self) -> None:
        row = self.table.currentRow()
        text = self.note.text().strip()
        if self.agent is None or not 0 <= row < len(self._items):
            self.message.setText(tr("Choose a released item first."))
            return
        if not text:
            self.message.setText(tr("Write what was seen."))
            return
        item = self._items[row]
        self.agent.enqueue(
            "POST",
            f"/v1/items/{item['id']}/observations",
            {"revision": item["released_revision"], "kind": self.kind.currentData(), "text": text},
        )
        self.note.clear()
        self.message.setText(tr("Observation saved; it is sent with the next sync."))
        self._sync_now()

    # --- status ------------------------------------------------------------------------------
    def _show_status(self, status: SyncStatus) -> None:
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
        self.reload()

    def _show_failure(self, text: str) -> None:
        self.sign_in_button.setEnabled(True)
        self.status_label.setText(tr("Not connected: {reason}").format(reason=text))

    # --- settings ----------------------------------------------------------------------------
    def _settings_path(self) -> Path:
        return self.data_root / "server.json"

    def _load_settings(self) -> dict[str, str]:
        try:
            value = json.loads(self._settings_path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return {k: str(v) for k, v in value.items()} if isinstance(value, dict) else {}

    def _save_settings(self, values: dict[str, str]) -> None:
        self.data_root.mkdir(parents=True, exist_ok=True)
        self._settings_path().write_text(json.dumps(values), encoding="utf-8")


__all__ = ["OBSERVATION_KINDS", "WarehouseView"]
