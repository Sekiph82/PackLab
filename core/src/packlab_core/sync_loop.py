"""PL-0505: the desktop sync agent running in the background of the user's session.

One daemon thread per open project cache: every ``interval_s`` it sends queued commands and
then follows the server feed. While the server is unreachable it backs off (doubling, up to
``max_backoff_s``); the first successful pass after an outage catches up at once, and
``sync_now()`` wakes it early (after an edit, or on "Sync now").

``on_status`` is called on the sync thread: the Studio must only emit a queued Qt signal
from it, never touch widgets. The UI calls ``sync_now()``, never ``run_once()`` (network
calls). On project close: disconnect, ``stop()`` and check it returned True before touching
the cache folder.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, replace

from .server_sync import ServerError, SyncAgent


@dataclass(frozen=True, slots=True)
class SyncStatus:
    online: bool = False
    last_ok_at: float | None = None
    waiting: int = 0  # commands still queued
    failed: int = 0  # commands the server refused (queue/failed)
    last_error: str = ""  # "sync_busy": another sync of this cache was running


class SyncLoop:
    def __init__(
        self,
        agent: SyncAgent,
        *,
        interval_s: float = 15.0,
        max_backoff_s: float = 300.0,
        on_status: Callable[[SyncStatus], None] | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.agent = agent
        self.interval_s = interval_s
        self.max_backoff_s = max_backoff_s
        self.on_status = on_status
        self.clock = clock
        self.status = SyncStatus()
        self._status_lock = threading.Lock()
        self._life_lock = threading.Lock()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        with self._life_lock:
            if self._thread is not None and self._thread.is_alive():
                if self._stop.is_set():  # an earlier stop() timed out: never two threads
                    raise RuntimeError("sync_still_stopping")
                return
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, name="packlab-sync", daemon=True)
            self._thread.start()

    def stop(self, timeout_s: float = 10.0) -> bool:
        """Stop and wait; True once the thread has ended (the cache is then free)."""
        with self._life_lock:
            self._stop.set()
            self._wake.set()
            thread = self._thread
        if thread is not None:
            thread.join(timeout_s)
            return not thread.is_alive()
        return True

    def sync_now(self) -> None:
        """Run a pass soon (after an edit was queued, or when the user asks)."""
        self._wake.set()

    def run_once(self) -> SyncStatus:
        """One pass: send the queue, then follow the feed. Never raises."""
        try:
            report = self.agent.flush()
            self.agent.catch_up()
        except ServerError as error:
            if error.code == "sync_already_running":  # not an outage: someone else syncs
                return self._publish(online=None, last_error="sync_busy")
            return self._publish(online=False, last_error=error.code)
        except Exception as error:  # noqa: BLE001 - the loop must survive a local bug too
            return self._publish(online=None, last_error=type(error).__name__)
        return self._publish(online=True, last_error="", ok_at=self.clock(), waiting=report.waiting)

    def _run(self) -> None:
        delay = self.interval_s
        while not self._stop.is_set():
            self._wake.clear()  # before the pass: a sync_now() during it is never lost
            if self._stop.is_set():  # stop() sets _stop before _wake: never missed here
                break
            status = self.run_once()
            if status.online or status.last_error == "sync_busy":
                delay = self.interval_s
            else:
                delay = min(delay * 2, self.max_backoff_s)
            self._wake.wait(delay)

    def _publish(
        self,
        *,
        online: bool | None,
        last_error: str,
        ok_at: float | None = None,
        waiting: int | None = None,
    ) -> SyncStatus:
        queued = waiting
        if queued is None:
            queued = len(list(self.agent.queue.glob("*.json")))
        failed = len(list(self.agent.failed.glob("*.json")))
        with self._status_lock:
            current = self.status
            status = replace(
                current,
                online=current.online if online is None else online,
                last_ok_at=ok_at if ok_at is not None else current.last_ok_at,
                waiting=queued,
                failed=failed,
                last_error=last_error,
            )
            self.status = status
        if self.on_status is not None:
            try:
                self.on_status(status)
            except Exception:  # noqa: BLE001, S110 - a UI callback never stops syncing
                pass
        return status


__all__ = ["SyncLoop", "SyncStatus"]
