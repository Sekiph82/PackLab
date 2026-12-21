"""Keep a local read-only projection of ERP master data in step with ERP (PL-0508).

ERP is the writer of product, material, packaging_item, supplier, supplier_price, warehouse,
fx_rate and crosswalk records. PackLab follows ERP's commit-ordered change feed:

1. no cursor yet, or ERP answers ``cursor_expired`` (410), or a gap is seen: take a consistent
   snapshot, load every page, then follow the feed from the snapshot's ``resume_cursor``;
2. otherwise read feed pages after the stored cursor until ``has_more`` is false.
3. contract 1.9.0 (ERP INT-N010): after a snapshot is saved PackLab confirms it complete, and
   after the pass is saved it acknowledges the last applied sequence with its cursor (the
   cursor carries ERP's feed epoch). Both are best effort: an ERP before 1.9.0 has no complete
   route and accepts the ack without checking the cursor.

The projection is saved atomically after every applied page, so a crash or a lost network
never loses or repeats an applied event (applying is idempotent on sequence and version).
Nothing here writes ERP data; the two confirmations above only tell ERP what PackLab holds.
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
SAVE_EVERY_PAGES = 20  # the file holds the whole projection: do not rewrite it on every page
STALE_LOCK_S = 3600.0


class FeedSource(Protocol):
    def feed_page(self, cursor: str | None, limit: int = 500) -> dict[str, Any]: ...

    def create_snapshot(self) -> dict[str, Any]: ...

    def snapshot_events(self, manifest: dict[str, Any]) -> list[dict[str, Any]]: ...

    # optional (contract 1.9.0): complete_snapshot(snapshot_id) and ack_feed(sequence, cursor)


@dataclass(frozen=True, slots=True)
class SyncReport:
    snapshots_taken: int
    events_applied: int
    last_sequence: int
    high_watermark: int
    lag: int
    finished_at: float
    snapshots_confirmed: int = 0  # contract 1.9.0: snapshots ERP confirmed as completely loaded
    acked: int | None = (
        None  # the sequence PackLab acknowledged (ERP keeps the highest it was sent)
    )
    confirm_errors: tuple[str, ...] = ()  # what ERP answered when a confirmation failed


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
        for attempt in range(20):  # Windows refuses the replace while a reader has the file open
            try:
                os.replace(tmp, target)
                break
            except PermissionError:
                if attempt == 19:
                    raise
                time.sleep(0.05 * (attempt + 1))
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
    """Bring the projection up to ERP's current high watermark (one pass, one writer).

    At most two snapshots per pass (a second expiry or gap stops with an error and is retried
    on the next pass). The file is saved after a snapshot, every SAVE_EVERY_PAGES feed pages and
    at the end; whatever was saved is a consistent (cursor, records) pair. A pass that reaches
    MAX_PAGES_PER_SYNC returns with lag > 0 instead of failing."""
    with _single_writer(Path(path)):
        snapshots = applied = confirmed = 0
        errors: list[str] = []
        high = projection.last_sequence
        pages = unsaved = 0
        while pages < MAX_PAGES_PER_SYNC:
            if not projection.cursor:
                if snapshots >= 2:
                    raise ErpContractError("erp_sync_snapshot_budget_used")
                snapshots += 1
                try:
                    high, snapshot_id = _load_snapshot(source, projection)
                except ErpContractError as error:
                    if getattr(error, "code", "") == "cursor_expired":  # snapshot expired
                        continue
                    raise
                save_projection(projection, path, high)
                unsaved = 0
                confirmed += _confirm(source, "complete_snapshot", (snapshot_id,), errors)
            try:
                page = source.feed_page(projection.cursor)
            except ErpContractError as error:
                # 410 pruned/restored, or 422 for a cursor ERP no longer understands
                if getattr(error, "code", "") in ("cursor_expired", "validation_failed"):
                    projection.cursor = None
                    continue
                raise
            pages += 1
            try:
                applied += projection.apply_page(page)
            except FeedGap:
                projection.cursor = None  # never apply out of order: rebuild from a snapshot
                continue
            high = int(page.get("high_watermark", projection.last_sequence))
            unsaved += 1
            if unsaved >= SAVE_EVERY_PAGES:
                save_projection(projection, path, high)
                unsaved = 0
            if not page.get("has_more"):
                break
        if unsaved:
            save_projection(projection, path, high)
        acked = None
        if projection.cursor and projection.last_sequence > 0:
            if _confirm(source, "ack_feed", (projection.last_sequence, projection.cursor), errors):
                acked = projection.last_sequence
    return SyncReport(
        snapshots_taken=snapshots,
        events_applied=applied,
        last_sequence=projection.last_sequence,
        high_watermark=high,
        lag=max(0, high - projection.last_sequence),
        finished_at=time.time(),
        snapshots_confirmed=confirmed,
        acked=acked,
        confirm_errors=tuple(errors),
    )


def _confirm(source: FeedSource, method: str, args: tuple[Any, ...], errors: list[str]) -> int:
    """Call an optional contract 1.9.0 confirmation; 1 when ERP accepted it. Best effort: the data
    is already saved, and an ERP before 1.9.0 refuses the complete call (no such route), so a
    refusal is recorded, not raised."""
    call = getattr(source, method, None)
    if call is None:
        return 0
    try:
        call(*args)
    except ErpContractError as error:
        errors.append(f"{method}: {getattr(error, 'code', '') or error}")
        return 0
    return 1


def _load_snapshot(source: FeedSource, projection: FeedProjection) -> tuple[int, str]:
    manifest = source.create_snapshot()
    records = [e for e in source.snapshot_events(manifest) if e.get("op", "upsert") == "upsert"]
    projection.load_snapshot(
        str(manifest["company_id"]),
        int(manifest["as_of_sequence"]),
        records,
        str(manifest["resume_cursor"]),
    )
    return int(manifest["as_of_sequence"]), str(manifest["snapshot_id"])


class _single_writer:  # noqa: N801 - used as a context manager
    """One sync per projection file at a time (a second writer could save an older state over
    a newer one). A lock older than STALE_LOCK_S is from a crashed process and is taken over."""

    def __init__(self, path: Path) -> None:
        self.lock = path.with_name(path.name + ".lock")

    def __enter__(self) -> None:
        self.lock.parent.mkdir(parents=True, exist_ok=True)
        try:
            fd = os.open(self.lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            try:
                age = time.time() - self.lock.stat().st_mtime
            except FileNotFoundError:
                age = STALE_LOCK_S
            if age < STALE_LOCK_S:
                raise ErpContractError("erp_sync_already_running") from None
            self.lock.unlink(missing_ok=True)
            fd = os.open(self.lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)

    def __exit__(self, *_exc: object) -> None:
        self.lock.unlink(missing_ok=True)


def records_of(
    projection: FeedProjection, entity: str, *, active_only: bool = True
) -> list[dict[str, Any]]:
    """Current ERP records of one entity (e.g. ``packaging_item``) from the projection: the
    ERP ``data`` fields plus the feed metadata ``feed_record_id`` and ``feed_version``. Those two
    names are PackLab's, so they never hide a payload field (e.g. supplier_price ``version``)
    and payload fields never overwrite them.

    With ``active_only=False`` deactivated records appear only if PackLab saw them before their
    tombstone through the feed; a snapshot carries only records that are active."""
    return [
        {**value["data"], "feed_record_id": record_id, "feed_version": value["version"]}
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
