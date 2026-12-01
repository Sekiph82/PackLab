"""ERP feed sync against an in-memory MOCK of ERP's feed/snapshot behaviour (not the real ERP)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from packlab_core.erp_client import ErpRequestError
from packlab_core.erp_contract import ErpContractError
from packlab_core.erp_sync import load_projection, records_of, save_projection, sync

COMPANY = "0b5c2f4e-7a1d-4e6b-9c3a-2f8e1d4c6a01"


class FakeErp:
    """Commit-ordered events; snapshot = latest upsert per record at a sequence."""

    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []
        self.pruned_before = 0  # events with sequence <= this are gone (cursor_expired)
        self.snapshots = 0
        self.skip_sequence: int | None = None  # deliver a page with a hole once
        self.expire_snapshot_pages = 0  # first N snapshot reads answer 410
        self.always_expire = False

    def commit(self, entity: str, record: str, version: int, data: dict | None) -> None:
        sequence = len(self.events) + 1
        event: dict[str, Any] = {
            "sequence": sequence,
            "event_id": f"00000000-0000-4000-8000-{sequence:012d}",
            "company_id": COMPANY,
            "entity": entity,
            "record_id": record,
            "op": "upsert" if data is not None else "tombstone",
            "version": version,
            "committed_at": "2026-12-01T09:00:00Z",
        }
        if data is not None:
            event["data"] = data
        self.events.append(event)

    def feed_page(self, cursor: str | None, limit: int = 500) -> dict[str, Any]:
        after = int(cursor.split(".")[1]) if cursor else 0
        if self.always_expire or after < self.pruned_before:
            raise ErpRequestError(410, "cursor_expired", "take a snapshot", False)
        rows = [e for e in self.events if e["sequence"] > after][:2]  # small pages
        if self.skip_sequence is not None and rows and rows[0]["sequence"] == self.skip_sequence:
            rows = rows[1:]
            self.skip_sequence = None
        last = rows[-1]["sequence"] if rows else after
        high = len(self.events)
        return {
            "company_id": COMPANY,
            "events": rows,
            "next_cursor": f"c.{last}",
            "has_more": last < high,
            "high_watermark": high,
        }

    def create_snapshot(self) -> dict[str, Any]:
        self.snapshots += 1
        high = len(self.events)
        return {
            "company_id": COMPANY,
            "snapshot_id": "s",
            "as_of_sequence": high,
            "entities": [],
            "resume_cursor": f"c.{high}",
            "expires_at": "2026-12-01T10:00:00Z",
        }

    def snapshot_events(self, manifest: dict[str, Any]) -> list[dict[str, Any]]:
        if self.expire_snapshot_pages:
            self.expire_snapshot_pages -= 1
            raise ErpRequestError(410, "cursor_expired", "snapshot expired", False)
        latest: dict[tuple[str, str], dict[str, Any]] = {}
        for event in self.events[: manifest["as_of_sequence"]]:
            latest[(event["entity"], event["record_id"])] = event
        return [e for e in latest.values() if e["op"] == "upsert"]


def _fresh(path: Path):  # noqa: ANN202
    return load_projection(path, COMPANY)


def test_first_sync_takes_a_snapshot_then_follows_the_feed(tmp_path: Path) -> None:
    erp = FakeErp()
    erp.commit("packaging_item", "p1", 1, {"code": "BTL-1L"})
    erp.commit("supplier", "s1", 1, {"code": "SUP-A"})
    path = tmp_path / "erp.json"
    report = sync(erp, _fresh(path), path)
    assert report.snapshots_taken == 1 and report.lag == 0
    erp.commit("packaging_item", "p1", 2, {"code": "BTL-1L-B"})
    erp.commit("packaging_item", "p2", 1, {"code": "CAP-28"})
    erp.commit("supplier", "s1", 2, None)  # deactivated
    second = sync(erp, _fresh(path), path)  # a new process: reads the saved cursor
    assert second.snapshots_taken == 0 and second.events_applied == 3
    projection = _fresh(path)
    assert [r["code"] for r in records_of(projection, "packaging_item")] == ["BTL-1L-B", "CAP-28"]
    assert records_of(projection, "supplier") == []
    assert len(records_of(projection, "supplier", active_only=False)) == 1


def test_expired_cursor_and_gaps_rebuild_from_a_snapshot(tmp_path: Path) -> None:
    erp = FakeErp()
    for n in range(5):
        erp.commit("material", f"m{n}", 1, {"code": f"M{n}"})
    path = tmp_path / "erp.json"
    sync(erp, _fresh(path), path)
    for n in range(5, 9):
        erp.commit("material", f"m{n}", 1, {"code": f"M{n}"})
    erp.pruned_before = 7  # events after our cursor were pruned
    report = sync(erp, _fresh(path), path)
    assert report.snapshots_taken == 1 and len(records_of(_fresh(path), "material")) == 9

    erp.commit("material", "m9", 1, {"code": "M9"})
    erp.commit("material", "m10", 1, {"code": "M10"})
    erp.skip_sequence = 10  # a page arrives with a hole
    report = sync(erp, _fresh(path), path)
    assert report.snapshots_taken == 1 and len(records_of(_fresh(path), "material")) == 11


def test_saved_file_is_company_bound_and_atomic(tmp_path: Path) -> None:
    path = tmp_path / "erp.json"
    erp = FakeErp()
    erp.commit("warehouse", "w1", 1, {"code": "WH-NBO"})
    projection = _fresh(path)
    sync(erp, projection, path)
    with pytest.raises(ErpContractError, match="another_company"):
        load_projection(path, "11111111-1111-4111-8111-111111111111")
    save_projection(projection, path, 1)
    assert not list(tmp_path.glob(".erp-projection.*"))  # no temp files left


def test_an_expired_snapshot_is_retried_and_the_budget_is_bounded(tmp_path: Path) -> None:
    erp = FakeErp()
    erp.commit("product", "x1", 1, {"code": "SKU-1"})
    erp.expire_snapshot_pages = 1
    path = tmp_path / "erp.json"
    report = sync(erp, _fresh(path), path)
    assert report.snapshots_taken == 2 and records_of(_fresh(path), "product")
    erp.always_expire = True  # ERP keeps refusing the cursor: give up after two snapshots
    with pytest.raises(ErpContractError, match="snapshot_budget"):
        sync(erp, _fresh(path), path)
    assert not (tmp_path / "erp.json.lock").exists()  # the lock is released on errors too


def test_one_writer_at_a_time(tmp_path: Path) -> None:
    path = tmp_path / "erp.json"
    (tmp_path / "erp.json.lock").write_text("1")
    with pytest.raises(ErpContractError, match="already_running"):
        sync(FakeErp(), _fresh(path), path)


def test_the_snapshot_save_records_the_snapshot_high_watermark(tmp_path: Path) -> None:
    import json

    erp = FakeErp()
    for n in range(3):
        erp.commit("fx_rate", f"r{n}", 1, {"rate": str(n)})
    path = tmp_path / "erp.json"
    sync(erp, _fresh(path), path)
    assert json.loads(path.read_text(encoding="utf-8"))["high_watermark"] == 3
