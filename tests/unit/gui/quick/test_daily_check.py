"""The in-app daily check (S31: ST18) with fake timers and a movable
clock: active only where the system scheduler cannot run MeManga and the
switch is on with a readable time; the next due time; one check per due
time, also after a sleep; rescheduling and stopping."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from memanga.gui.quick.core.daily_check import DailyCheck, stored_time


class Timeout:
    def __init__(self):
        self.slots = []

    def connect(self, slot):
        self.slots.append(slot)

    def emit(self):
        for slot in list(self.slots):
            slot()


class FakeTimer:
    def __init__(self, parent=None):
        self.timeout = Timeout()
        self.single = False
        self.interval = 0
        self.active = False

    def setSingleShot(self, value):
        self.single = value

    def setInterval(self, value):
        self.interval = value

    def start(self, ms=None):
        if ms is not None:
            self.interval = ms
        self.active = True

    def stop(self):
        self.active = False


class Clock:
    def __init__(self, now):
        self.now = now

    def __call__(self):
        return self.now


class Config:
    def __init__(self, enabled=True, time="18:00"):
        self.data = {"cron.enabled": enabled, "cron.time": time}

    def get(self, key, default=None):
        return self.data.get(key, default)


def _make(enabled=True, time="18:00", supported=False, now=datetime(2026, 12, 9, 10, 0)):
    timers = []

    def make_timer(parent):
        timer = FakeTimer(parent)
        timers.append(timer)
        return timer

    checks = []
    clock = Clock(now)
    controller = SimpleNamespace(config=Config(enabled, time))
    daily = DailyCheck(controller, lambda: checks.append(clock.now), supported=lambda: supported,
                       timers=make_timer, clock=clock)
    return SimpleNamespace(daily=daily, due=timers[0], tick=timers[1], checks=checks,
                           clock=clock, config=controller.config)


# 1
def test_inactive_where_the_system_scheduler_is_supported(qapp):
    made = _make(supported=True)
    made.daily.start()
    assert made.daily.next_due() is None
    assert (made.due.active, made.tick.active) == (False, False)


# 2
@pytest.mark.parametrize(("enabled", "time"), [(False, "18:00"), (True, "25:00"),
                                               (True, "soon"), ("yes", "18:00")])
def test_inactive_while_switched_off_or_with_an_unreadable_time(qapp, enabled, time):
    made = _make(enabled=enabled, time=time)
    made.daily.start()
    assert made.daily.next_due() is None
    assert (made.due.active, made.tick.active) == (False, False)


# 3
def test_the_next_due_time_is_today_or_tomorrow(qapp):
    made = _make(time="18:00")
    made.daily.start()
    assert made.daily.next_due() == datetime(2026, 12, 9, 18, 0)
    assert made.due.active and made.due.single
    assert made.due.interval == 8 * 3600 * 1000
    assert (made.tick.active, made.tick.interval) == (True, 30_000)
    late = _make(time="06:30")
    late.daily.start()
    assert late.daily.next_due() == datetime(2026, 12, 10, 6, 30)
    # YAML reads an unquoted 18:00 as 1080 minutes.
    number = _make(time=1080)
    number.daily.start()
    assert number.daily.next_due() == datetime(2026, 12, 9, 18, 0)
    assert (stored_time(1080), stored_time("7:05"), stored_time(None)) == ("18:00", "7:05",
                                                                           "06:00")


# 4
def test_a_due_time_starts_one_check_and_moves_to_the_next_day(qapp):
    made = _make(time="18:00")
    made.daily.start()
    made.clock.now = datetime(2026, 12, 9, 18, 0, 0, 500)
    made.due.timeout.emit()
    assert made.checks == [datetime(2026, 12, 9, 18, 0, 0, 500)]
    assert made.daily.next_due() == datetime(2026, 12, 10, 18, 0)
    made.tick.timeout.emit()  # not due again
    assert len(made.checks) == 1
    # A timer that fires early waits for the rest.
    made.clock.now = datetime(2026, 12, 10, 17, 59, 30)
    made.due.timeout.emit()
    assert len(made.checks) == 1
    assert made.due.interval == 30_000


# 5
def test_the_tick_catches_a_time_missed_during_sleep(qapp):
    made = _make(time="18:00")
    made.daily.start()
    made.clock.now = datetime(2026, 12, 9, 17, 0)
    made.tick.timeout.emit()
    assert made.checks == []
    made.clock.now = datetime(2026, 12, 9, 23, 15)  # woke after the time
    made.tick.timeout.emit()
    assert made.checks == [datetime(2026, 12, 9, 23, 15)]
    assert made.daily.next_due() == datetime(2026, 12, 10, 18, 0)


# 6
def test_reschedule_follows_a_new_time_and_stop_ends_the_timers(qapp):
    made = _make(time="18:00")
    made.daily.reschedule()  # not started: nothing runs
    assert made.daily.next_due() is None
    made.daily.start()
    made.config.data["cron.time"] = "12:00"
    made.daily.reschedule()
    assert made.daily.next_due() == datetime(2026, 12, 9, 12, 0)
    made.config.data["cron.enabled"] = False
    made.daily.reschedule()
    assert made.daily.next_due() is None
    assert (made.due.active, made.tick.active) == (False, False)
    made.config.data["cron.enabled"] = True
    made.daily.reschedule()
    made.daily.stop()
    assert (made.due.active, made.tick.active, made.daily.next_due()) == (False, False, None)
    made.clock.now += timedelta(days=1)
    made.tick.timeout.emit()
    made.due.timeout.emit()
    assert made.checks == []


# 7
def test_a_failing_check_call_is_logged_and_the_schedule_goes_on(qapp, caplog):
    clock = Clock(datetime(2026, 12, 9, 10, 0))
    timers = []

    def make_timer(parent):
        timers.append(FakeTimer(parent))
        return timers[-1]

    def broken():
        raise RuntimeError("no check")

    daily = DailyCheck(SimpleNamespace(config=Config()), broken, supported=lambda: False,
                       timers=make_timer, clock=clock)
    daily.start()
    clock.now = datetime(2026, 12, 9, 18, 1)
    with caplog.at_level(logging.ERROR, logger="memanga.gui.quick"):
        timers[0].timeout.emit()
    assert "The daily check could not start" in caplog.text
    assert daily.next_due() == datetime(2026, 12, 10, 18, 0)
