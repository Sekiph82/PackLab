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
    loop = SyncLoop(_agent(base, tmp_path), interval_s=60)  # only sync_now() can wake it soon
    loop.start()
    try:
        loop.agent.enqueue("POST", "/v1/items", CASE)
        loop.sync_now()
        deadline = time.monotonic() + 10
        while not loop.agent.cached_items() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert loop.agent.cached_items() and loop.status.online
    finally:
        assert loop.stop()
    loop.start()  # a clean stop can be restarted
    assert loop.stop()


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


def test_busy_lock_and_local_bugs_are_not_outages(base: str, tmp_path: Path) -> None:
    """Review V01 1 and lows: online and last_ok_at survive; no backoff for a busy lock."""
    from packlab_core import server_sync

    loop = SyncLoop(_agent(base, tmp_path))
    first = loop.run_once()
    assert first.online and first.last_ok_at is not None
    with server_sync._SingleWriter(tmp_path / "sync.lock"):  # another sync of this cache
        busy = loop.run_once()
    assert busy.online and busy.last_error == "sync_busy" and busy.last_ok_at == first.last_ok_at

    def broken_feed(*_args: object, **_kw: object) -> int:
        raise KeyError("cursor")

    loop.agent.catch_up = broken_feed  # type: ignore[method-assign]
    bug = loop.run_once()
    assert bug.online and bug.last_error == "KeyError"
    offline = SyncLoop(_agent("http://127.0.0.1:9", tmp_path))
    offline.status = first
    down = offline.run_once()
    assert not down.online and down.last_ok_at == first.last_ok_at  # kept across the outage
