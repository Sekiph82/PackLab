"""PL-0517: the capability reconciliation CSV accounts for every one of the 590 rows."""

import csv
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CSV_PATH = ROOT / "docs" / "ecosystem" / "PL-0517_CAPABILITY_RECONCILIATION.csv"
STATUSES = {"done", "partial", "external", "not_started", "out_of_scope", "not_packlab"}


def _rows() -> list[dict[str, str]]:
    with CSV_PATH.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def test_every_capability_id_exactly_once_with_allowed_status() -> None:
    rows = _rows()
    assert sorted(int(r["row_id"]) for r in rows) == list(range(1, 591))
    assert {r["status"] for r in rows} <= STATUSES
    for row in rows:
        assert row["title"] and row["owner_system"] and row["evidence"], row["row_id"]


def test_titles_match_the_capability_inventory() -> None:
    text = (ROOT / "docs" / "POVU_SOFTWARE_CAPABILITIES_590.md").read_text(encoding="utf-8")
    titles = {int(n): t.strip() for n, t in re.findall(r"^(\d+)\. (.+)$", text, re.M)}
    assert {int(r["row_id"]): r["title"] for r in _rows()} == titles


def test_done_rows_have_no_open_task() -> None:
    # ponytail: only explicit PL-nnnn tokens are checked, not the inside of "a..b" ranges.
    tasks = (ROOT / "TASKS.md").read_text(encoding="utf-8")
    open_ids = set(re.findall(r"^- \[ \] \*\*(PL-\d{4})\*\*", tasks, re.M))
    for row in _rows():
        if row["status"] == "done":
            assert not open_ids & set(re.findall(r"PL-\d{4}", row["task_ids"])), row["row_id"]
