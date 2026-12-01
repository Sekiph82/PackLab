"""Keep a local read-only projection of ERP master data in step with ERP (PL-0508).

ERP is the writer of product, material, packaging_item, supplier, supplier_price, warehouse,
fx_rate and crosswalk records. PackLab follows ERP's commit-ordered change feed:

1. no cursor yet, or ERP answers ``cursor_expired`` (410), or a gap is seen: take a consistent
   snapshot, load every page, then follow the feed from the snapshot's ``resume_cursor``;
2. otherwise read feed pages after the stored cursor until ``has_more`` is false.

The projection is saved atomically after every applied page, so a crash or a lost network
never loses or repeats an applied event (applying is idempotent on sequence and version).
Nothing here writes to ERP.
"""

from __future__ import annotations

import json
import os
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from .erp_contract import ErpContractError, FeedGap, FeedProjection

PROJECTION_FORMAT = "packlab.erp-projection.v1"
MAX_PAGES_PER_SYNC = 10_000


class FeedSource(Protocol):
    def feed_page(self, cursor: str | None, limit: int = 500) -> dict[str, Any]: ...

    def create_snapshot(self) -> dict[str, Any]: ...

    def snapshot_events(self, manifest: dict[str, Any]) -> list[dict[str, Any]]: ...


@dataclass(frozen=True, slots=True)
class SyncReport:
    snapshots_taken: int
    events_applied: int
    last_sequence: int
    high_watermark: int
    lag: int
    finished_at: float


def save_projection(projection: FeedProjection, path: Path, high_watermark: int = 0) -> None:
    body = {
        "format": PROJECTION_FORMAT,
        "company_id": projection.company_id,
        "last_sequence": projection.last_sequence,
        "cursor": projection.cursor,
        "high_watermark": high_watermark,
        "saved_at": time.time(),
        "records": [
            {"entity": entity, "record_id": record_id, **value}
            for (entity, record_id), value in sorted(projection.records.items())
        ],
    }
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=".erp-projection.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(body, handle, sort_keys=True)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, target)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def load_projection(path: Path, company_id: str) -> FeedProjection:
    """The saved projection, or an empty one (no file yet). A file for another company or in
    another format is refused rather than silently mixed."""
    target = Path(path)
    projection = FeedProjection(company_id)
    if not target.exists():
        return projection
    body = json.loads(target.read_text(encoding="utf-8"))
    if body.get("format") != PROJECTION_FORMAT:
        raise ErpContractError("erp_projection_format_unknown")
    if body.get("company_id") != company_id:
        raise ErpContractError("erp_projection_for_another_company")
    projection.last_sequence = int(body["last_sequence"])
    projection.cursor = body.get("cursor")
    projection.records = {
        (str(r["entity"]), str(r["record_id"])): {
            "version": int(r["version"]),
            "active": bool(r["active"]),
            "data": dict(r["data"]),
        }
        for r in body.get("records", [])
    }
    return projection


def sync(source: FeedSource, projection: FeedProjection, path: Path) -> SyncReport:
    """Bring the projection up to ERP's current high watermark (one pass)."""
    snapshots = applied = 0
    high = 0
    pages = 0
    while pages < MAX_PAGES_PER_SYNC:
        if not projection.cursor:
            _load_snapshot(source, projection)
            snapshots += 1
            save_projection(projection, path, high)
        try:
            page = source.feed_page(projection.cursor)
        except ErpContractError as error:
            if getattr(error, "code", "") == "cursor_expired" and snapshots < 2:
                projection.cursor = None  # pruned or restored: start again from a snapshot
                continue
            raise
        pages += 1
        try:
            applied += projection.apply_page(page)
        except FeedGap:
            if snapshots >= 2:
                raise
            projection.cursor = None  # never apply out of order: rebuild from a snapshot
            continue
        high = int(page.get("high_watermark", projection.last_sequence))
        save_projection(projection, path, high)
        if not page.get("has_more"):
            break
    else:
        raise ErpContractError("erp_sync_page_limit_reached")
    return SyncReport(
        snapshots_taken=snapshots,
        events_applied=applied,
        last_sequence=projection.last_sequence,
        high_watermark=high,
        lag=max(0, high - projection.last_sequence),
        finished_at=time.time(),
    )


def _load_snapshot(source: FeedSource, projection: FeedProjection) -> None:
    manifest = source.create_snapshot()
    records = [e for e in source.snapshot_events(manifest) if e.get("op", "upsert") == "upsert"]
    projection.load_snapshot(
        str(manifest["company_id"]),
        int(manifest["as_of_sequence"]),
        records,
        str(manifest["resume_cursor"]),
    )


def records_of(
    projection: FeedProjection, entity: str, *, active_only: bool = True
) -> list[dict[str, Any]]:
    """Current ERP records of one entity (e.g. ``packaging_item``) from the projection."""
    return [
        {"record_id": record_id, "version": value["version"], **value["data"]}
        for (kind, record_id), value in sorted(projection.records.items())
        if kind == entity and (value["active"] or not active_only)
    ]


__all__ = [
    "PROJECTION_FORMAT",
    "FeedSource",
    "SyncReport",
    "load_projection",
    "records_of",
    "save_projection",
    "sync",
]
