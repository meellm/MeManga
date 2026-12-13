"""Automatic library checks: 3 s after start, again after each interval,
800 ms after the network comes back, and on request.

The next check is kept as a wall-clock time. A single-shot timer is the
normal path; a 30 s tick also runs a check that is overdue, because Qt does
not promise that a long timer counts the time the system slept.

Runs on the GUI thread. No exception leaves a timer slot.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any, Callable

from PySide6.QtCore import QObject, QTimer, Signal

from ...workers import check_failed_outright

logger = logging.getLogger("memanga.gui.quick")

START_DELAY_MS = 3000
RECOVER_DELAY_MS = 800
TICK_MS = 30_000
MIN_INTERVAL_S = 60
RETRY_AFTER_FAILURE_S = 300
DEFAULT_INTERVAL_S = 3600
# QTimer intervals are an int of milliseconds.
MAX_TIMER_MS = 2**31 - 1


class AutoCheck(QObject):
    """When the library is checked next, and whether a check runs now."""

    changed = Signal()

    def __init__(self, controller: Any, parent: QObject | None = None,
                 now: Callable[[], datetime] = datetime.now) -> None:
        super().__init__(parent)
        self._controller = controller
        self._now = now
        self._checking = False
        self._progress = (0, 0)
        self._last_failed = False
        self._next_due: datetime | None = None
        self._due_timer = QTimer(self)
        self._due_timer.setSingleShot(True)
        self._due_timer.timeout.connect(self._on_due_timer)
        self._tick = QTimer(self)
        self._tick.setInterval(TICK_MS)
        self._tick.timeout.connect(self._on_tick)

    # ── state, read by the view model ───────────────────────────────

    def checking(self) -> bool:
        return self._checking

    def progress(self) -> tuple[int, int]:
        """``(current, total)``; ``(0, 0)`` when unknown."""
        return self._progress

    def last_failed(self) -> bool:
        return self._last_failed

    def enabled(self) -> bool:
        return bool(self._controller.config.get("gui.auto_check", True))

    def next_due(self) -> datetime | None:
        """When the next automatic check runs; None when they are off."""
        return self._next_due

    def interval_s(self) -> int:
        """``gui.auto_check_interval`` in seconds, at least
        ``MIN_INTERVAL_S``; a value that is not a number is the default."""
        raw = self._controller.config.get("gui.auto_check_interval", DEFAULT_INTERVAL_S)
        try:
            value = int(raw)
        except (TypeError, ValueError):
            value = DEFAULT_INTERVAL_S
        return max(MIN_INTERVAL_S, value)

    # ── actions ─────────────────────────────────────────────────────

    def start(self) -> None:
        self._tick.start()
        if self.enabled():
            self._arm(self._now() + timedelta(milliseconds=START_DELAY_MS))
        else:
            self._next_due = None
            self.changed.emit()

    def stop(self) -> None:
        """Stop both timers; nothing runs afterwards."""
        self._due_timer.stop()
        self._tick.stop()

    def reschedule(self) -> None:
        """Apply a changed auto-check setting or interval."""
        if not self.enabled():
            self._due_timer.stop()
            self._next_due = None
        elif not self._checking:
            last = self._last_check()
            if last is None:
                self._arm(self._now() + timedelta(seconds=self.interval_s()), emit=False)
            else:
                due = last + timedelta(seconds=self.interval_s())
                self._arm(max(self._now(), due), emit=False)
        self.changed.emit()

    def check_now(self) -> str:
        """Check the library now: "started", or why not: "busy",
        "offline" (a new probe is asked for), "empty" or "closing"."""
        if self._closing():
            return "closing"
        if self._checking:
            return "busy"
        if self._offline():
            self._controller.network.force_recheck()
            return "offline"
        manga = self._controller.config.get("manga", [])
        if not manga:
            return "empty"
        self._run(manga)
        return "started"

    # ── bus handlers, subscribed by the controller ──────────────────

    def on_check_progress(self, data) -> None:
        if data.get("request_id") is not None:
            return
        # A check started elsewhere (a page) shows too.
        self._checking = True
        self._progress = (int(data.get("current", data.get("done", 0))),
                          int(data.get("total", 0)))
        self.changed.emit()

    def on_check_complete(self, data) -> None:
        """After the controller's own handler, which writes ``last_check``."""
        if data.get("request_id") is not None:
            return
        if data.get("queue_all") and not self._checking:
            return
        self._checking = False
        self._progress = (0, 0)
        self._last_failed = check_failed_outright(data)
        if self.enabled():
            delay = RETRY_AFTER_FAILURE_S if self._last_failed else self.interval_s()
            self._arm(self._now() + timedelta(seconds=delay), emit=False)
        self.changed.emit()

    def on_network_recovered(self) -> None:
        if self.enabled() and not self._closing():
            self._arm(self._now() + timedelta(milliseconds=RECOVER_DELAY_MS))

    # ── internals ───────────────────────────────────────────────────

    def _closing(self) -> bool:
        return bool(self._controller.closing)

    def _offline(self) -> bool:
        network = self._controller.network
        return network is not None and not network.is_online

    def _last_check(self) -> datetime | None:
        raw = self._controller.state.get("last_check")
        if not raw:
            return None
        try:
            return datetime.fromisoformat(raw)
        except (TypeError, ValueError):
            return None

    def _arm(self, at: datetime, emit: bool = True) -> None:
        self._next_due = at
        ms = int((at - self._now()).total_seconds() * 1000)
        self._due_timer.start(max(0, min(MAX_TIMER_MS, ms)))
        if emit:
            self.changed.emit()

    def _begin(self) -> None:
        self._checking = True
        self._progress = (0, 0)
        self._last_failed = False
        self._due_timer.stop()
        self.changed.emit()

    def _run(self, manga) -> None:
        self._begin()
        controller = self._controller
        controller.worker.check_updates(manga, controller.state, controller.config)

    def _due(self) -> None:
        """The automatic check, when it is due (the widget interface's
        ``_auto_check``, repeating)."""
        if self._closing():
            return
        if not self.enabled():
            self._next_due = None
            self.changed.emit()
            return
        if self._checking:
            return  # its completion arms the next one
        if self._offline():
            return  # the network's return runs it
        last = self._last_check()
        interval = self.interval_s()
        if last is not None and (self._now() - last).total_seconds() < interval:
            self._arm(last + timedelta(seconds=interval))
            return
        manga = self._controller.config.get("manga", [])
        if not manga:
            self._arm(self._now() + timedelta(seconds=interval))
            return
        self._run(manga)

    def _on_due_timer(self) -> None:
        try:
            self._due()
        except Exception:
            logger.exception("The automatic check failed to start")

    def _on_tick(self) -> None:
        try:
            due = self._next_due
            if due is not None and self._now() >= due and not self._checking:
                self._due()
        except Exception:
            logger.exception("The automatic check failed to start")
