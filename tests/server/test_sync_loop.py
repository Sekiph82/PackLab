"""PL-0505: the background sync loop against a real local PackLab Server."""

# ruff: noqa: F811 - pytest fixture "base" is imported and used as an argument

from __future__ import annotations

import time
from pathlib import Path

from packlab_core.server_sync import PackLabServerClient, SyncAgent
from packlab_core.sync_loop import SyncLoop, SyncStatus
from tests.server.test_server_api import base  # noqa: F401 - fixture

CASE = {"kind": "shipping_case", "name": "Case", "payload": {}, "assets": []}


def _agent(url: str, folder: Path) -> SyncAgent:
    client = PackLabServerClient(url, lambda: "design-token", timeout_s=5, allow_loopback_http=True)
    return SyncAgent(client, folder)


def test_offline_then_back_online_catches_up(base: str, tmp_path: Path) -> None:
    offline = SyncLoop(_agent("http://127.0.0.1:9", tmp_path))
    offline.agent.enqueue("POST", "/v1/items", CASE)
    status = offline.run_once()
    assert not status.online and status.waiting == 1 and status.last_error == "unreachable"
    seen: list[SyncStatus] = []
    online = SyncLoop(_agent(base, tmp_path), on_status=seen.append)
    status = online.run_once()  # sends the queue, then catches up from the feed
    assert status.online and status.waiting == 0 and status.last_ok_at is not None
    assert len(online.agent.cached_items()) == 1 and seen[-1] == status


def test_the_loop_runs_in_the_background_and_stops(base: str, tmp_path: Path) -> None:
    loop = SyncLoop(_agent(base, tmp_path), interval_s=0.05)
    loop.start()
    try:
        loop.agent.enqueue("POST", "/v1/items", CASE)
        loop.sync_now()
        deadline = time.monotonic() + 10
        while not loop.agent.cached_items() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert loop.agent.cached_items() and loop.status.online
    finally:
        loop.stop()
    assert loop._thread is not None and not loop._thread.is_alive()


def test_backoff_doubles_while_offline_and_a_failing_callback_never_stops_it(
    tmp_path: Path,
) -> None:
    def broken(_status: SyncStatus) -> None:
        raise RuntimeError("ui gone")

    loop = SyncLoop(
        _agent("http://127.0.0.1:9", tmp_path), interval_s=1, max_backoff_s=5, on_status=broken
    )
    delays: list[float] = []

    def wait(delay: float) -> bool:
        delays.append(delay)
        if len(delays) == 5:
            loop._stop.set()
        return False

    loop._wake.wait = wait  # type: ignore[method-assign]
    loop._run()
    assert delays == [2, 4, 5, 5, 5]
