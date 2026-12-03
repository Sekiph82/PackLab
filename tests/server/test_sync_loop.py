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


def test_a_stop_just_before_the_wake_is_cleared_still_stops(tmp_path: Path) -> None:
    """Review V02: the loop re-checks the stop flag right after clearing the wake event."""
    import threading

    loop = SyncLoop(_agent("http://127.0.0.1:9", tmp_path), interval_s=60)
    loop.run_once = lambda: loop.status  # type: ignore[method-assign]  # no network
    real_clear = loop._wake.clear

    def stop_lands_now() -> None:
        loop._stop.set()  # stop() between the while check and the clear
        loop._wake.set()
        real_clear()

    loop._wake.clear = stop_lands_now  # type: ignore[method-assign]
    thread = threading.Thread(target=loop._run)
    thread.start()
    thread.join(5)
    assert not thread.is_alive()


def test_a_timed_out_stop_blocks_start_until_the_old_pass_ends(tmp_path: Path) -> None:
    import threading

    gate = threading.Event()
    loop = SyncLoop(_agent("http://127.0.0.1:9", tmp_path), interval_s=60)

    def slow_pass():  # noqa: ANN202
        gate.wait(10)
        return loop.status

    loop.run_once = slow_pass  # type: ignore[method-assign]
    loop.start()
    assert loop.stop(0.2) is False
    try:
        loop.start()
        raise AssertionError("start() must refuse while the old thread runs")
    except RuntimeError as error:
        assert "sync_still_stopping" in str(error)
    gate.set()
    assert loop._thread is not None
    loop._thread.join(5)
    loop.start()
    gate.set()
    assert loop.stop()
