"""PL-0517: the capability reconciliation CSV accounts for every one of the 590 rows."""

import csv
import re
from collections import Counter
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


TASK_ID = r"PL-POVU-VAULT-\d{3}|IMG-V3-\d{2}|PL-\d{4}"


def _ids(group: str) -> list[str]:
    """Task ids in one ';' group; 'PL-0202..PL-0219' and 'IMG-V3-01..IMG-V3-04' are expanded."""
    ids = []
    for first, last in re.findall(rf"({TASK_ID})(?:\.\.((?:{TASK_ID})))?", group):
        if not last:
            ids.append(first)
            continue
        prefix, width = first.rsplit("-", 1)[0], len(first.rsplit("-", 1)[1])
        lo, hi = int(first.rsplit("-", 1)[1]), int(last.rsplit("-", 1)[1])
        assert last.startswith(prefix) and lo < hi, group
        ids += [f"{prefix}-{n:0{width}d}" for n in range(lo, hi + 1)]
    return ids


def test_cited_tasks_exist_with_the_claimed_checkbox_state() -> None:
    tasks = (ROOT / "TASKS.md").read_text(encoding="utf-8")
    state = dict(
        (task, box) for box, task in re.findall(rf"^- \[([ x])\] \*\*({TASK_ID})\b", tasks, re.M)
    )
    for row in _rows():
        for group in filter(None, (g.strip() for g in row["task_ids"].split(";"))):
            want = "x" if group.endswith("(checked)") else " "
            assert row["status"] != "done" or want == "x", row["row_id"]
            for task in _ids(group):
                assert state.get(task) == want, (row["row_id"], task, state.get(task))


def test_markdown_summary_counts_match_csv() -> None:
    text = CSV_PATH.with_suffix(".md").read_text(encoding="utf-8")
    shown = {
        s: int(n) for s, n in re.findall(r"^\| (\w+) \| (\d+) \|$", text, re.M) if s in STATUSES
    }
    counts = Counter(r["status"] for r in _rows())
    assert shown == {s: counts[s] for s in STATUSES}
