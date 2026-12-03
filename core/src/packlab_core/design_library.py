"""Design department edits on the PackLab Server (PL-0504): drafts, checkout, release.

Every write carries an Idempotency-Key. A key belongs to one logical edit: the same request
sent again after a lost answer (no answer, a 5xx) reuses its key, so the server applies it
once; a new edit gets a new key. Edits and releases carry ``expected_version``: when someone
else changed the item first, or holds its checkout, the server refuses and the caller gets a
``DesignConflict`` saying who or which version. Nothing is ever overwritten silently.
Released revisions are immutable on the server: a save after a release starts a new draft.
"""

from __future__ import annotations

import json
import re
import uuid
from typing import Any

from .server_sync import PackLabServerClient, ServerError

RELEASE_METRIC_STATUSES = ("DESIGN_NOMINAL", "METRIC_UNVERIFIED")  # METRIC_VERIFIED: PL-0510


class DesignConflict(ServerError):
    """The server refused an edit: a newer version exists, or another user holds checkout."""

    def __init__(self, error: ServerError) -> None:
        super().__init__(error.status, error.code, error.detail)
        self.holder: str | None = None
        self.server_version: int | None = None
        if error.code == "checked_out_by_other":
            self.holder = error.detail or None
        else:
            found = re.search(r"\d+", error.detail)
            self.server_version = int(found.group()) if found else None


_CONFLICTS = frozenset({"version_conflict", "checked_out_by_other"})


class DesignLibrary:
    def __init__(self, client: PackLabServerClient) -> None:
        self.client = client
        self._keys: dict[str, str] = {}  # request -> its key, until the server answered

    # --- reads -------------------------------------------------------------------------------
    def items(self) -> list[dict[str, Any]]:
        """Every item this role may see (drafts too for design/admin; released for others)."""
        return list(self.client.call("GET", "/v1/items")[1]["items"])

    def item(self, item_id: str) -> dict[str, Any]:
        return self.client.item(item_id)

    # --- writes ------------------------------------------------------------------------------
    def create(self, kind: str, name: str, payload: dict[str, Any]) -> dict[str, Any]:
        body = {"kind": kind, "name": name, "payload": payload, "assets": []}
        return self._write("POST", "/v1/items", body)

    def checkout(self, item_id: str) -> dict[str, Any]:
        return self._call("POST", f"{_path(item_id)}/checkout", {})

    def checkin(self, item_id: str) -> None:
        self._call("POST", f"{_path(item_id)}/checkin", {})

    def save(
        self,
        item_id: str,
        expected_version: int,
        payload: dict[str, Any],
        assets: list[str] | None = None,
    ) -> dict[str, Any]:
        """``assets`` replaces the draft's list: pass the loaded ones to keep them."""
        body = {"expected_version": expected_version, "payload": payload, "assets": assets or []}
        return self._write("PUT", f"{_path(item_id)}/draft", body)

    def release(
        self, item_id: str, expected_version: int, metric_status: str = "DESIGN_NOMINAL"
    ) -> dict[str, Any]:
        if metric_status not in RELEASE_METRIC_STATUSES:
            raise ValueError(f"metric_status must be one of {RELEASE_METRIC_STATUSES}")
        body = {"expected_version": expected_version, "metric_status": metric_status}
        return self._write("POST", f"{_path(item_id)}/release", body)

    def _write(self, method: str, path: str, body: dict[str, Any]) -> dict[str, Any]:
        request = json.dumps([method, path, body], sort_keys=True)
        key = self._keys.setdefault(request, str(uuid.uuid4()))
        try:
            answer = self._call(method, path, body, key=key)
        except ServerError as error:
            if error.status == 0 or error.status >= 500:
                raise  # no definite answer: the retry of this same edit reuses the key
            self._keys.pop(request, None)  # a concurrent identical write may have answered
            raise
        self._keys.pop(request, None)
        return answer

    def _call(
        self, method: str, path: str, body: object, *, key: str | None = None
    ) -> dict[str, Any]:
        try:
            return dict(self.client.call(method, path, body, key=key)[1] or {})
        except ServerError as error:
            if error.code in _CONFLICTS:
                raise DesignConflict(error) from None
            raise


def _path(item_id: str) -> str:
    return f"/v1/items/{uuid.UUID(item_id)}"  # an id is a UUID: nothing else reaches the URL


__all__ = ["RELEASE_METRIC_STATUSES", "DesignConflict", "DesignLibrary"]
