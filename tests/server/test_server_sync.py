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


def test_one_sync_run_per_cache_and_a_crash_leaves_no_lock(tmp_path: Path) -> None:
    agent = SyncAgent(_client("http://127.0.0.1:9", "t"), tmp_path)
    (tmp_path / "sync.lock").write_text("left by a crashed process")
    assert agent.flush().waiting == 0  # an old lock file alone blocks nothing
    with server_sync._SingleWriter(tmp_path / "sync.lock"):  # another run holds the lock
        with pytest.raises(ServerError, match="sync_already_running"):
            agent.flush()
    agent.flush()


def test_commands_keep_their_order_within_one_clock_tick(tmp_path: Path, monkeypatch) -> None:  # noqa: ANN001
    """Review H1: the order is a persisted number, never the clock."""
    agent = SyncAgent(_client("http://127.0.0.1:9", "t"), tmp_path)
    for n in range(30):
        agent.enqueue("PUT", f"/v1/items/x/{n}", {"n": n})
    assert [c["body"]["n"] for c in agent.pending()] == list(range(30))
    for path in sorted(agent.queue.glob("*.json"))[:29]:
        path.unlink()  # sent
    agent.enqueue("PUT", "/v1/items/x/30", {"n": 30})
    assert [c["body"]["n"] for c in agent.pending()] == [29, 30]


def test_a_crashed_enqueue_never_blocks_the_queue(tmp_path: Path, monkeypatch) -> None:  # noqa: ANN001
    """Review V02 N1: a command gets its number only once it is fully written."""
    agent = SyncAgent(_client("http://127.0.0.1:9", "t"), tmp_path)
    agent.enqueue("PUT", "/v1/items/x/1", {"n": 1})

    def crash(*_args: object) -> None:
        raise OSError("power cut")

    monkeypatch.setattr(server_sync.os, "link", crash)
    with pytest.raises(OSError):
        agent.enqueue("PUT", "/v1/items/x/2", {"n": 2})
    monkeypatch.undo()
    agent.enqueue("PUT", "/v1/items/x/3", {"n": 3})
    assert [c["body"]["n"] for c in agent.pending()] == [1, 3]
    assert not any(p.stat().st_size == 0 for p in agent.queue.glob("*.json"))


def test_several_processes_can_enqueue_at_once(tmp_path: Path) -> None:
    """Review V02 N1/N2: no empty claims, no lost commands, each process keeps its order."""
    import subprocess
    import sys

    core = str(Path(__file__).resolve().parents[2] / "core" / "src")
    script = (
        "import sys; sys.path.insert(0, sys.argv[1]);"
        "from pathlib import Path;"
        "from packlab_core.server_sync import PackLabServerClient, SyncAgent;"
        "a = SyncAgent(PackLabServerClient('http://127.0.0.1:9', lambda: 't',"
        " allow_loopback_http=True), Path(sys.argv[2]));"
        "[a.enqueue('PUT', '/v1/x', {'p': sys.argv[3], 'n': n}) for n in range(60)]"
    )
    runs = [
        subprocess.Popen([sys.executable, "-c", script, core, str(tmp_path), str(p)])
        for p in range(4)
    ]
    assert all(run.wait(timeout=120) == 0 for run in runs)
    agent = SyncAgent(_client("http://127.0.0.1:9", "t"), tmp_path)
    queued = agent.pending()
    assert len(queued) == 240
    for p in range(4):
        mine = [c["body"]["n"] for c in queued if c["body"]["p"] == str(p)]
        assert mine == list(range(60))


def test_lost_final_answer_and_json_objects_and_foreign_paths(base: str, tmp_path: Path) -> None:
    """Review H2, H3, M1."""
    client = _client(base, "design-token")
    source = tmp_path / "asset.json"
    source.write_bytes(b'{"a":1}')  # an object that is itself valid JSON
    real_call = client.call

    def lose_final_answer(method: str, path: str, body: object = None, **kw: object):  # noqa: ANN202
        answer = real_call(method, path, body, **kw)  # type: ignore[arg-type]
        if method == "PUT" and answer[1].get("complete"):
            return real_call(method, path, body, **kw)  # type: ignore[arg-type]  # resend: 404
        return answer

    client.call = lose_final_answer  # type: ignore[method-assign]
    sha = client.upload(source)
    client.call = real_call  # type: ignore[method-assign]
    item = client.call("POST", "/v1/items", {**CASE, "assets": [sha]}, key="with-asset")[1]
    assert item["id"] and client.object_bytes(sha) == b'{"a":1}'
    for path in ("@evil.example/v1/items", "//evil.example/v1", "v1/items"):
        with pytest.raises(ServerError, match="path_invalid"):
            client.call("GET", path)


def test_a_restored_server_feed_rebuilds_the_cache(base: str, tmp_path: Path) -> None:
    """Review M3: a cursor beyond the server's end starts again from 0."""
    design = _client(base, "design-token")
    item = design.call("POST", "/v1/items", CASE, key="m3")[1]
    agent = SyncAgent(design, tmp_path / "d")
    (tmp_path / "d" / "cursor.json").write_text('{"after": 999}')
    assert agent.catch_up() >= 1 and agent.cached_item(item["id"]) is not None
    assert agent.cursor < 999
