"""PL-0505: the desktop sync agent against a real local PackLab Server."""

# ruff: noqa: F811 - pytest fixture "base" is imported and used as an argument

from __future__ import annotations

import os
from pathlib import Path

import pytest

from packlab_core import server_sync
from packlab_core.server_sync import PackLabServerClient, ServerError, SyncAgent
from tests.server.test_server_api import base  # noqa: F401 - fixture


def _client(url: str, token: str) -> PackLabServerClient:
    return PackLabServerClient(url, lambda: token, timeout_s=5, allow_loopback_http=True)


CASE = {
    "kind": "shipping_case",
    "name": "Case 12x",
    "payload": {"inside_mm": [250, 188, 175]},
    "assets": [],
}


def test_queued_changes_wait_offline_and_go_out_once(base: str, tmp_path: Path) -> None:  # noqa: F811
    offline = SyncAgent(_client("http://127.0.0.1:9", "design-token"), tmp_path / "design")
    offline.enqueue("POST", "/v1/items", CASE)
    report = offline.flush()
    assert (report.sent, report.waiting) == (0, 1)  # unreachable: kept, in order
    online = SyncAgent(_client(base, "design-token"), tmp_path / "design")
    queued = online.pending()[0]
    # the answer to a first send was lost: the same key is sent again by flush
    first = online.client.call("POST", "/v1/items", queued["body"], key=queued["key"])[1]
    assert online.flush().sent == 1 and not online.pending()
    listed = online.client.call("GET", "/v1/items")[1]["items"]
    assert [item["id"] for item in listed] == [first["id"]]  # applied once


def test_a_refused_command_is_kept_for_the_user_and_does_not_block(
    base: str, tmp_path: Path
) -> None:  # noqa: F811
    agent = SyncAgent(_client(base, "wh-token"), tmp_path / "wh")
    agent.enqueue("POST", "/v1/items", CASE)  # warehouse may not create items
    report = agent.flush()
    assert (report.sent, report.failed, report.waiting) == (0, 1, 0)
    kept = list(agent.failed.glob("*.json"))
    assert len(kept) == 1 and '"status": 403' in kept[0].read_text(encoding="utf-8")


def test_a_reconnected_desktop_catches_up_from_its_cursor(base: str, tmp_path: Path) -> None:  # noqa: F811
    design = _client(base, "design-token")
    item = design.call("POST", "/v1/items", CASE, key="k1")[1]
    wh = SyncAgent(_client(base, "wh-token"), tmp_path / "wh")
    wh.catch_up()
    assert wh.cached_items() == []  # a draft is not the warehouse's to see
    design.call(
        "POST",
        f"/v1/items/{item['id']}/release",
        {"expected_version": item["version"], "metric_status": "DESIGN_NOMINAL"},
        key="k2",
    )
    assert wh.catch_up() >= 1 and wh.cached_item(item["id"])["released_revision"] == 1
    cursor = wh.cursor
    assert cursor > 0 and wh.catch_up() == 0 and wh.cursor == cursor


def test_a_large_file_upload_resumes(base: str, tmp_path: Path, monkeypatch) -> None:  # noqa: F811, ANN001
    monkeypatch.setattr(server_sync, "CHUNK_BYTES", 40_000)
    source = tmp_path / "scan.ply"
    source.write_bytes(os.urandom(100_000))
    client = _client(base, "design-token")
    real_call = client.call
    lost = {"done": False}

    def lose_one_answer(method: str, path: str, body: object = None, **kw: object):  # noqa: ANN202
        answer = real_call(method, path, body, **kw)  # type: ignore[arg-type]
        if method == "PUT" and not lost["done"]:
            lost["done"] = True
            return real_call(method, path, body, **kw)  # type: ignore[arg-type]  # resend
        return answer

    client.call = lose_one_answer  # type: ignore[method-assign]
    sha = client.upload(source)
    assert lost["done"]  # a chunk was sent twice and the upload resumed from the server count
    assert len(sha) == 64 and client.upload(source) == sha  # already stored the second time


def test_one_sync_process_per_cache(tmp_path: Path) -> None:
    agent = SyncAgent(_client("http://127.0.0.1:9", "t"), tmp_path)
    (tmp_path / "sync.lock").write_text("1")
    with pytest.raises(ServerError, match="sync_already_running"):
        agent.flush()
