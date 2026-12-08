"""The composition root of the Qt Quick interface's core: the event pump,
the background tasks, the notifier and the end of a run.

Everything here runs on the GUI thread. Worker threads publish on the
thread-safe event bus and never emit Qt signals; the pump handles their
events on the GUI thread. No exception leaves a timer slot (PySide6 6.8.0
reports it late, PYSIDE-2900): each slot catches and logs.
"""

from __future__ import annotations

import logging
import time
from typing import Any, Callable

from PySide6.QtCore import QObject, QTimer, Signal

from ...events import EventBus
from .batches import DownloadBatches
from .new_chapters import NewChapters
from .notifier import Notifier
from .tasks import Tasks

logger = logging.getLogger("memanga.gui.quick")

POLL_MS = 100
SHUTDOWN_WAIT_S = 10.0
SHUTDOWN_STEP_S = 0.05
DRAIN_ROUNDS = 20


class EventPump(QObject):
    """Handles the event bus on the GUI thread, every ``POLL_MS``."""

    def __init__(self, events: Any, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._events = events
        self._timer = QTimer(self)
        self._timer.setInterval(POLL_MS)
        self._timer.timeout.connect(self.tick)

    def start(self) -> None:
        if not self._timer.isActive():
            self._timer.start()

    def stop(self) -> None:
        self._timer.stop()

    def running(self) -> bool:
        return self._timer.isActive()

    def interval_ms(self) -> int:
        return self._timer.interval()

    def tick(self) -> int:
        """Handle the waiting events (at most ``EventBus.POLL_CAP``); returns
        how many. Never raises."""
        try:
            return self._events.poll()
        except Exception:
            logger.exception("Handling events failed")
            return 0

    def drain(self, rounds: int = DRAIN_ROUNDS) -> bool:
        """Tick until the queue is found empty (True) or ``rounds`` are used
        up (False)."""
        for _ in range(rounds):
            if self.tick() < EventBus.POLL_CAP:
                return True
        return False


class AppController(QObject):
    """The services of one run and what happens between them: events,
    notifications, toasts, timers, and the end of the run."""

    networkRecovered = Signal()

    def __init__(self, *, config: Any, state: Any, events: Any, worker: Any, network: Any,
                 trackers: Any, toasts: Any, parent: QObject | None = None,
                 clock: Callable[[], float] = time.time,
                 monotonic: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        super().__init__(parent)
        self.config = config
        self.state = state
        self.events = events
        self.worker = worker
        self.network = network
        self.trackers = trackers
        self.toasts = toasts
        self._clock = clock
        self._monotonic = monotonic
        self._sleep = sleep
        self.closing = False
        self._started = False
        self._shut_down = False
        self._subscriptions: list[tuple[str, Callable]] = []
        self.pump = EventPump(events, self)
        self.tasks = Tasks(events, worker)
        self.notifier = Notifier(lambda: self.state, events)
        self.new_chapters = NewChapters(config_of=lambda: self.config,
                                        state_of=lambda: self.state)
        self.batches = DownloadBatches(notifier=self.notifier, toast=self.toast,
                                       is_closing=self.is_closing,
                                       settle=self.new_chapters.settle_new_chapter_download)
        self._subscribe("download_queued", self.batches.note_attempt)
        self._subscribe("download_started", self.batches.note_attempt)
        self._subscribe("download_complete", self.batches.on_download_complete)
        self._subscribe("download_error", self.batches.on_download_error)
        self._subscribe("download_cancelled", self.batches.on_download_cancelled)

    def _subscribe(self, event: str, handler: Callable) -> None:
        self._subscriptions.append((event, handler))
        self.events.subscribe(event, handler)

    def is_closing(self) -> bool:
        return self.closing

    def toast(self, text: str, kind: str = "info") -> None:
        """A window-wide toast; nothing while closing."""
        if self.closing or self.toasts is None:
            return
        self.toasts.show(text, kind)

    # ── the run ─────────────────────────────────────────────────────

    def start(self) -> None:
        """Start the pump and the network checks. A second call does
        nothing."""
        if self._started:
            return
        self._started = True
        self.pump.start()
        if self.network is not None and self.config.get("gui.network_check", True):
            self.network.start()

    def shutdown(self) -> None:
        """End the run: save, stop downloads, wait for owned work, stop
        everything, save once more. Asks nothing (the close questions come
        later); every step runs even when an earlier one fails. A second
        call does nothing."""
        if self._shut_down:
            return
        self._shut_down = True
        self._step("saving the settings", self._save_config)
        self._step("saving the state", self._save_state)
        self.closing = True
        self._step("stopping downloads", self._stop_downloads)
        self._step("waiting for running work", self._wait_for_owned_work)
        # No event is handled after this point.
        self._step("stopping the event pump", self.pump.stop)
        self._step("stopping the timers", self._stop_timers)
        self._step("stopping the trackers", self._stop_trackers)
        self._step("the final save", self._final_save)
        self._step("stopping the worker", self._stop_worker)
        self._step("stopping the network checks", self._stop_network)
        self._step("unsubscribing", self._unsubscribe_all)

    @staticmethod
    def _step(name: str, fn: Callable[[], object]) -> None:
        try:
            fn()
        except Exception:
            logger.exception("Closing: %s failed", name)

    def _save_config(self) -> None:
        if not self.config.flush_pending():
            logger.error("The settings could not be saved to %s",
                         self.config.config_path.name)

    def _save_state(self) -> None:
        state = self.state
        if not state.load_error and not state.flush_pending():
            logger.error("The state could not be saved to %s", state.state_path.name)

    def _stop_downloads(self) -> None:
        if self.worker is not None:
            self.worker.stop_downloads()

    def _owned_jobs(self) -> tuple[int, int]:
        return tuple(self.worker.owned_jobs()) if self.worker is not None else (0, 0)

    def _wait_for_owned_work(self) -> None:
        """Until no chapter and no counted job is left and their events are
        handled, at most ``SHUTDOWN_WAIT_S``."""
        deadline = self._monotonic() + SHUTDOWN_WAIT_S
        while True:
            jobs = self._owned_jobs()
            if sum(jobs) == 0 and self.pump.tick() < EventBus.POLL_CAP:
                return
            if self._monotonic() >= deadline:
                logger.warning("Closing without waiting longer: %d download(s) and "
                               "%d job(s) still running", jobs[0], jobs[1])
                return
            self._sleep(SHUTDOWN_STEP_S)

    def _stop_timers(self) -> None:
        """The controller's own timers (none yet besides the pump)."""

    def _stop_trackers(self) -> None:
        if self.trackers is not None:
            self.trackers.shutdown()

    def _final_save(self) -> None:
        state = self.state
        if not state.load_error and not state.flush_pending():
            logger.error("The last changes could not be saved to %s", state.state_path.name)
            late = len(self.batches.saved_while_closing)
            if late:
                # Their records were in the changes that were not saved.
                logger.error("%d chapter(s) finished downloading while closing; their "
                             "files are saved but that was not recorded", late)

    def _stop_worker(self) -> None:
        if self.worker is not None:
            self.worker.shutdown()

    def _stop_network(self) -> None:
        if self.network is not None:
            self.network.stop()

    def _unsubscribe_all(self) -> None:
        for event, handler in self._subscriptions:
            self.events.unsubscribe(event, handler)
        self._subscriptions.clear()
        self.tasks.close()
