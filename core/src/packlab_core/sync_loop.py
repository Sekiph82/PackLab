"""PL-0505: the desktop sync agent running in the background of the user's session.

One daemon thread per open project cache: every ``interval_s`` it sends queued commands and
then follows the server feed. While the server is unreachable it backs off (doubling, up to
``max_backoff_s``) and the first successful contact after an outage catches up at once.
``status`` is a plain snapshot the Studio status bar can show; nothing here touches Qt.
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
    last_error: str = ""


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
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is None or not self._thread.is_alive():
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, name="packlab-sync", daemon=True)
            self._thread.start()

    def stop(self, timeout_s: float = 10.0) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread is not None:
            self._thread.join(timeout_s)

    def sync_now(self) -> None:
        """Run a pass soon (after an edit was queued, or when the user asks)."""
        self._wake.set()

    def run_once(self) -> SyncStatus:
        """One pass: send the queue, then follow the feed. Never raises."""
        try:
            report = self.agent.flush()
            self.agent.catch_up()
        except ServerError as error:
            waiting = len(list(self.agent.queue.glob("*.json")))
            self._publish(
                replace(self.status, online=False, waiting=waiting, last_error=error.code)
            )
            return self.status
        except Exception as error:  # noqa: BLE001 - the loop must survive anything
            self._publish(replace(self.status, online=False, last_error=type(error).__name__))
            return self.status
        failed = len(list(self.agent.failed.glob("*.json")))
        self._publish(SyncStatus(True, self.clock(), report.waiting, failed, ""))
        return self.status

    def _run(self) -> None:
        delay = self.interval_s
        while not self._stop.is_set():
            status = self.run_once()
            delay = self.interval_s if status.online else min(delay * 2, self.max_backoff_s)
            self._wake.wait(delay)
            self._wake.clear()

    def _publish(self, status: SyncStatus) -> None:
        self.status = status
        if self.on_status is not None:
            try:
                self.on_status(status)
            except Exception:  # noqa: BLE001, S110 - a UI callback never stops syncing
                pass


__all__ = ["SyncLoop", "SyncStatus"]
