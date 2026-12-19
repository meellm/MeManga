"""The daily library check inside the app, for builds where the system's
scheduler cannot run MeManga (the packaged desktop build, a container):
at the time of "Enable daily auto-check" the app starts the same check
as "Check now" while it is open. A day missed because the app was closed
is covered by the check the app always makes at start.

The next check is kept as a wall-clock time. A single-shot timer is the
normal path; a 30 s tick also runs a check that is overdue, because Qt
does not promise that a long timer counts the time the system slept (the
pattern of ``auto_check``).

Runs on the GUI thread. No exception leaves a timer slot.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any, Callable

from PySide6.QtCore import QObject, QTimer

from ....cron import parse_schedule_time, running_in_container, scheduled_checks_supported

logger = logging.getLogger("memanga.gui.quick")

TICK_MS = 30_000
# QTimer intervals are an int of milliseconds.
MAX_TIMER_MS = 2**31 - 1
DEFAULT_TIME = "06:00"


def system_scheduler() -> bool:
    """Whether the system's scheduler can run the daily check: an install
    that has the command-line entry point, outside a container (which has
    no cron daemon)."""
    return scheduled_checks_supported() and not running_in_container()


def stored_time(value: Any) -> str:
    """``cron.time`` as text. YAML reads an unquoted 18:00 as the number
    1080 (minutes); that reads back as "18:00"."""
    if isinstance(value, int) and not isinstance(value, bool) and 0 <= value < 24 * 60:
        return f"{value // 60:02d}:{value % 60:02d}"
    return DEFAULT_TIME if value is None else str(value)


class DailyCheck(QObject):
    """When the in-app daily check runs next."""

    def __init__(self, controller: Any, start_check: Callable[[], Any], *,
                 supported: Callable[[], bool] = system_scheduler,
                 timers: Callable[[QObject], Any] = QTimer,
                 clock: Callable[[], datetime] = datetime.now,
                 parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._controller = controller
        self._start_check = start_check
        self._supported = supported
        self._clock = clock
        self._running = False
        self._next_due: datetime | None = None
        self._due_timer = timers(self)
        self._due_timer.setSingleShot(True)
        self._due_timer.timeout.connect(self._on_due_timer)
        self._tick = timers(self)
        self._tick.setInterval(TICK_MS)
        self._tick.timeout.connect(self._on_tick)

    def next_due(self) -> datetime | None:
        """When the next in-app check runs; None when there is none."""
        return self._next_due

    def start(self) -> None:
        """Start following the setting (with the other timers)."""
        self._running = True
        self.reschedule()

    def stop(self) -> None:
        """End both timers; nothing runs afterwards."""
        self._running = False
        self._next_due = None
        self._due_timer.stop()
        self._tick.stop()

    def reschedule(self) -> None:
        """Apply the saved switch and time (after a save or a reset)."""
        time = self._time()
        if time is None or not self._running:
            self._next_due = None
            self._due_timer.stop()
            self._tick.stop()
            return
        self._arm(self._next_after(self._clock(), time))
        self._tick.start()

    # ── internals ───────────────────────────────────────────────────

    def _time(self) -> tuple[int, int] | None:
        """(hour, minute) when the in-app check applies, else None."""
        try:
            if self._supported():
                return None
        except Exception:
            logger.exception("Whether the system scheduler can be used is unknown")
            return None
        config = getattr(self._controller, "config", None)
        if config is None or config.get("cron.enabled", False) is not True:
            return None
        return parse_schedule_time(stored_time(config.get("cron.time", DEFAULT_TIME)))

    @staticmethod
    def _next_after(now: datetime, time: tuple[int, int]) -> datetime:
        due = now.replace(hour=time[0], minute=time[1], second=0, microsecond=0)
        return due if due > now else due + timedelta(days=1)

    def _arm(self, at: datetime) -> None:
        self._next_due = at
        ms = int((at - self._clock()).total_seconds() * 1000)
        self._due_timer.start(max(0, min(MAX_TIMER_MS, ms)))

    def _run_if_due(self) -> None:
        due = self._next_due
        if due is None:
            return
        now = self._clock()
        if now < due:
            self._arm(due)  # a timer that fired early
            return
        try:
            self._start_check()
        except Exception:
            logger.exception("The daily check could not start")
        time = self._time()
        if time is None:
            self.reschedule()
            return
        self._arm(self._next_after(now, time))

    def _on_due_timer(self) -> None:
        try:
            self._run_if_due()
        except Exception:
            logger.exception("The daily check failed")

    def _on_tick(self) -> None:
        try:
            due = self._next_due
            if due is not None and self._clock() >= due:
                self._run_if_due()
        except Exception:
            logger.exception("The daily check failed")
