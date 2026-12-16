"""Server-side ERP publisher (PL-0514): released packaging reaches ERP with every Studio closed.

A release whose payload carries ``erp_spec`` (the contract ``spec_content`` built on the
desktop) is queued in ``erp_outbox`` in the release's own transaction, so nothing is lost when
ERP or the network is down. This publisher, running in the server process (``start``) or once
from the command line, drains the queue oldest first through ``packlab_core.erp_client`` with
the PackLab service account (client credentials):

- the server sets ``source`` (its item id and revision) and ``supersedes_release_id``, uploads
  the revision's artifacts it holds, then binds the approval to the exact content digest;
- the approver is the person who released, by IdP subject (``idp:<uuid>``); a static-token
  user has no IdP identity and is refused (ERP gate E3), never invented;
- ERP is idempotent on ``release_id`` (fixed at queue time), so a retry after a lost answer
  never makes a second release;
- an item's revisions go in order: a revision waits while an earlier one is pending; once a
  later one is delivered the earlier pending/failed ones are ``superseded`` and never sent;
- retryable failures back off exponentially; a refusal is kept as ``failed`` with its code
  (``--retry-failed`` queues those again once the cause is fixed);
- each entry is claimed with a lease first, so two publishers never send it at once.

Settings come from the environment only (the secret never from a file in Git):
PACKLAB_ERP_BASE_URL, PACKLAB_ERP_TOKEN_URL, PACKLAB_ERP_CLIENT_ID, PACKLAB_ERP_CLIENT_SECRET,
optional PACKLAB_ERP_AUDIENCE ("" omits it), PACKLAB_ERP_UPLOAD_ORIGINS (comma separated),
PACKLAB_ERP_INTERVAL_S. Only a mock of ERP is tested; the real ERP stays an external gate.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import os
import threading
import time
import uuid
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from packlab_core.erp_client import (
    ERP_AUDIENCE,
    ClientCredentials,
    ErpClient,
    ErpRequestError,
    TokenRequestError,
)
from packlab_core.erp_contract import ErpContractError, packaging_spec_release, spec_digest

from .store import LibraryStore, StoreError

log = logging.getLogger("packlab_server.erp_publisher")
BACKOFF_FIRST_S = 30.0
BACKOFF_MAX_S = 3600.0
LEASE_S = 600.0  # one claimed entry: artifact uploads and the release, with client timeouts
MIN_INTERVAL_S = 5.0


class ErpPublisher:
    def __init__(
        self,
        store: LibraryStore,
        client: ErpClient,
        *,
        clock: Callable[[], float] = time.time,
        interval_s: float = 30.0,
    ) -> None:
        self.store = store
        self.client = client
        self._clock = clock
        self.interval_s = interval_s
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def run_once(self) -> dict[str, int]:
        """Deliver what is due (``outbox_due`` keeps each item's revisions in order). Stops at
        the first retryable failure: ERP, the network or the service account is down for all.

        Retried, never dropped: a failure of the token request (any status: RFC 6749 lets
        ``invalid_client``/``invalid_scope`` come back as 400), ERP's 401 after a fresh token
        (setup), and whatever ERP marks retryable (5xx, 429 and its ``retryable`` flag). Any
        other ERP refusal belongs to this release and is kept as ``failed``."""
        counts = {"delivered": 0, "failed": 0, "retry": 0}
        for entry in self.store.outbox_due(self._clock()):
            release_id = entry["release_id"]
            if not self.store.outbox_claim(release_id, self._clock(), LEASE_S):
                continue  # another publisher has it
            try:
                created, answer = self.client.import_packaging_release(self._message(entry))
            except ErpRequestError as error:
                setup = isinstance(error, TokenRequestError) or error.status == 401
                if setup or error.retryable or error.status == 408:
                    delay = min(BACKOFF_MAX_S, BACKOFF_FIRST_S * 2 ** int(entry["attempts"]))
                    self.store.outbox_mark(
                        release_id, "pending", next_at=self._clock() + delay, error=str(error)
                    )
                    log.warning("ERP release %s retry in %.0f s: %s", release_id, delay, error)
                    counts["retry"] += 1
                    break
                self._fail(release_id, str(error), counts)
            except (ErpContractError, StoreError, OSError) as error:
                self._fail(release_id, f"{type(error).__name__}: {error}", counts)
            else:
                self.store.outbox_mark(release_id, "delivered", erp_answer=answer)
                log.info("ERP release %s delivered (created=%s)", release_id, created)
                counts["delivered"] += 1
        return counts

    def _fail(self, release_id: str, error: str, counts: dict[str, int]) -> None:
        self.store.outbox_mark(release_id, "failed", error=error)
        log.error("ERP release %s refused: %s", release_id, error)
        counts["failed"] += 1

    def _message(self, entry: Mapping[str, Any]) -> dict[str, Any]:
        item_id, revision = str(entry["item_id"]), int(entry["revision"])
        subject = str(entry["approver"]).removeprefix("idp:")
        if not str(entry["approver"]).startswith("idp:") or not _is_uuid(subject):
            raise ErpContractError("approver_has_no_idp_subject (gate E3)")
        content = dict(entry["payload"]["erp_spec"])
        source: dict[str, Any] = {
            "system": "packlab",
            "asset_id": item_id,
            "revision_id": f"{item_id}:{revision}",
        }
        previous = self.store.outbox_last_delivered(item_id, revision)
        if previous:
            source["supersedes_release_id"] = previous
        content["source"] = source
        content.pop("artifacts", None)
        artifacts = [
            self._upload(a, entry["assets"])
            for a in entry["payload"]["erp_spec"].get("artifacts", [])
        ]
        if artifacts:
            content["artifacts"] = artifacts
        released_at = _iso(float(entry["released_at"]))
        approval = {
            "decision": "approved",
            "approver": {"user_id": subject, "display_name": entry["approver_name"] or subject},
            "decided_at": released_at,
            "content_sha256": spec_digest(content),
            "reason": f"Released in PackLab Server, revision {revision} ({entry['metric_status']})",
            "source_approval_id": f"{item_id}:{revision}",
        }
        return packaging_spec_release(
            content, approval=approval, released_at=released_at, release_id=str(entry["release_id"])
        )

    def _upload(self, artifact: Mapping[str, Any], assets: list[str]) -> dict[str, Any]:
        """Upload an artifact of this revision from the server's object store."""
        sha = artifact.get("content_sha256")
        if not isinstance(sha, str) or sha not in assets:
            raise ErpContractError("erp_spec_artifact_not_an_asset_of_this_revision")
        # the store names objects by digest (no extension): announce the revision's own name,
        # which ERP checks against the media type
        return self.client.upload_artifact(
            self.store.object_path(sha),
            str(artifact.get("media_type")),
            str(artifact.get("kind")),
            file_name=str(artifact.get("file_name") or sha),
        )

    # --- in-process background loop --------------------------------------------------------
    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, name="erp-publisher", daemon=True)
        self._thread.start()

    def stop(self, timeout_s: float = 120.0) -> None:
        """Stop and wait for the pass in flight, so the store is closed only afterwards. An
        entry cut off by a longer wait keeps its lease and is sent again later (idempotent)."""
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout_s)

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.run_once()
            except Exception:  # never let the loop die; the outbox keeps everything
                if not self._stop.is_set():  # at shutdown the store may already be closed
                    log.exception("ERP publisher pass failed")
            self._stop.wait(self.interval_s)


def from_env(store: LibraryStore, env: Mapping[str, str] = os.environ) -> ErpPublisher | None:
    """The publisher configured by PACKLAB_ERP_*, or None when PACKLAB_ERP_BASE_URL is unset."""
    base = env.get("PACKLAB_ERP_BASE_URL", "").strip()
    if not base:
        return None
    required = ("PACKLAB_ERP_TOKEN_URL", "PACKLAB_ERP_CLIENT_ID", "PACKLAB_ERP_CLIENT_SECRET")
    missing = [name for name in required if not env.get(name, "").strip()]
    if missing:  # names only, never values
        raise ValueError("ERP publisher settings missing: " + ", ".join(missing))
    try:
        interval = float(env.get("PACKLAB_ERP_INTERVAL_S", "30"))
    except ValueError:
        raise ValueError("PACKLAB_ERP_INTERVAL_S must be a number of seconds") from None
    if not interval >= MIN_INTERVAL_S:  # also refuses NaN
        raise ValueError(f"PACKLAB_ERP_INTERVAL_S must be at least {MIN_INTERVAL_S:g}")
    loopback = env.get("PACKLAB_ERP_ALLOW_LOOPBACK_HTTP") == "1"  # local tests only
    token = ClientCredentials(
        env["PACKLAB_ERP_TOKEN_URL"].strip(),
        env["PACKLAB_ERP_CLIENT_ID"].strip(),
        env["PACKLAB_ERP_CLIENT_SECRET"],
        audience=env.get("PACKLAB_ERP_AUDIENCE", ERP_AUDIENCE) or None,
        allow_loopback_http=loopback,
    )
    origins = [o.strip() for o in env.get("PACKLAB_ERP_UPLOAD_ORIGINS", "").split(",") if o.strip()]
    client = ErpClient(base, token, upload_origins=origins, allow_loopback_http=loopback)
    return ErpPublisher(store, client, interval_s=interval)


def _iso(at: float) -> str:
    return dt.datetime.fromtimestamp(at, dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _is_uuid(value: str) -> bool:
    try:
        return str(uuid.UUID(value)) == value.lower()
    except ValueError:
        return False


def main(argv: list[str] | None = None) -> None:
    """``python -m packlab_server.erp_publisher --data DIR [--retry-failed]``: one pass, then
    the outbox state (no secrets) as JSON."""
    parser = argparse.ArgumentParser(prog="packlab_server.erp_publisher")
    parser.add_argument("--data", type=Path, default=os.environ.get("PACKLAB_SERVER_DATA"))
    parser.add_argument("--retry-failed", action="store_true")
    args = parser.parse_args(argv)
    if args.data is None:
        parser.error("--data (or PACKLAB_SERVER_DATA) is required")
    store = LibraryStore(args.data)
    try:
        if args.retry_failed:
            store.outbox_requeue_failed()
        publisher = from_env(store)
        if publisher is None:
            parser.error("PACKLAB_ERP_BASE_URL is not set")
        counts = publisher.run_once()
        print(json.dumps({"pass": counts, "outbox": store.outbox()}, indent=2))
    finally:
        store.close()


if __name__ == "__main__":
    main()
