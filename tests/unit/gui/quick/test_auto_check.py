"""Automatic library checks: when they run, what they start, and what a
result arms next. Timers are never waited for: the slots and handlers are
called directly with an injected clock."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from memanga.gui.quick.core import auto_check as auto_mod

NOW = datetime(2026, 12, 8, 17, 0, 0)
LIBRARY = [{"title": "M", "status": "reading", "mode": "manual"}]


class Clock:
    def __init__(self, at=NOW):
        self.at = at

    def __call__(self):
        return self.at


class Recorder:
    def __init__(self):
        self.count = 0

    def hit(self):
        self.count += 1


@pytest.fixture
def clock(controller):
    made = Clock()
    controller.auto_check._now = made
    return made


@pytest.fixture
def auto(controller, clock):
    return controller.auto_check


def _library(controller, manga=LIBRARY):
    controller.config.set("manga", list(manga))


def _last_check(controller, at):
    controller.state.set("last_check", at.isoformat() if isinstance(at, datetime) else at)


# 1
def test_start_arms_the_first_check_three_seconds_ahead(controller, auto):
    auto.start()
    assert auto.next_due() == NOW + timedelta(seconds=3)
    assert auto._due_timer.isActive() and auto._due_timer.isSingleShot()
    assert 2900 <= auto._due_timer.interval() <= 3000
    assert auto._tick.isActive() and auto._tick.interval() == 30_000


def test_start_with_auto_check_off_arms_nothing(controller, auto):
    controller.config.set("gui.auto_check", False)
    auto.start()
    assert auto.next_due() is None
    assert auto._due_timer.isActive() is False


# 2
def test_due_without_last_check_starts_one_check(controller, auto):
    _library(controller)
    auto._due()
    assert controller.worker.checks == [(LIBRARY, controller.state, controller.config, {})]
    assert auto.checking() is True
    assert auto._due_timer.isActive() is False


# 3
def test_due_after_a_recent_check_waits_for_the_interval(controller, auto):
    _library(controller)
    _last_check(controller, NOW - timedelta(minutes=10))
    auto._due()
    assert controller.worker.checks == []
    assert auto.checking() is False
    assert auto.next_due() == NOW - timedelta(minutes=10) + timedelta(seconds=3600)
    assert auto._due_timer.isActive()


# 4
def test_due_with_an_unreadable_last_check_checks(controller, auto):
    _library(controller)
    _last_check(controller, "yesterday-ish")
    auto._due()
    assert len(controller.worker.checks) == 1


# 5
def test_due_offline_waits_for_the_network(controller, auto):
    _library(controller)
    auto.start()
    due = auto.next_due()
    controller.network.is_online = False
    auto._due()
    assert controller.worker.checks == []
    assert auto.next_due() == due
    controller.network.is_online = True
    auto.on_network_recovered()
    assert auto.next_due() == NOW + timedelta(milliseconds=800)
    assert auto._due_timer.interval() == 800


# 6
def test_due_with_an_empty_library_arms_a_full_interval(controller, auto):
    auto._due()
    assert controller.worker.checks == []
    assert auto.next_due() == NOW + timedelta(seconds=3600)


# 7
def test_due_does_nothing_while_closing(controller, auto):
    _library(controller)
    auto.start()
    controller.closing = True
    auto._due()
    assert controller.worker.checks == []
    assert auto.checking() is False


def test_due_does_nothing_while_checking(controller, auto):
    _library(controller)
    auto._due()
    auto._due()
    assert len(controller.worker.checks) == 1


# 8
@pytest.mark.parametrize("raw, used", [(10, 60), (0, 60), ("soon", 3600), (None, 3600),
                                        (7200, 7200), ("900", 900)])
def test_interval_floor_and_default(controller, auto, raw, used):
    controller.config.set("gui.auto_check_interval", raw)
    assert auto.interval_s() == used
    auto._due()   # empty library: one interval ahead
    assert auto.next_due() == NOW + timedelta(seconds=used)


# 9
def test_progress_events_set_current_and_total(controller, auto):
    auto.on_check_progress({"current": 3, "total": 12, "title": "M"})
    assert auto.checking() is True
    assert auto.progress() == (3, 12)
    auto.on_check_progress({"current": 9, "total": 12, "request_id": 4})
    assert auto.progress() == (3, 12)


# 10
def test_completion_arms_the_next_interval(controller, auto):
    _library(controller)
    auto._due()
    auto.on_check_complete({"results": [], "errors": []})
    assert auto.checking() is False
    assert auto.progress() == (0, 0)
    assert auto.last_failed() is False
    assert auto.next_due() == NOW + timedelta(seconds=3600)


def test_an_outright_failed_check_retries_after_five_minutes(controller, auto):
    _library(controller)
    auto._due()
    auto.on_check_complete({"results": [], "errors": ["offline"]})
    assert auto.last_failed() is True
    assert auto.next_due() == NOW + timedelta(seconds=300)


def test_a_correlated_completion_changes_nothing(controller, auto):
    _library(controller)
    auto._due()
    auto.on_check_complete({"results": [], "errors": ["x"], "request_id": 7})
    assert auto.checking() is True
    assert auto.last_failed() is False


def test_a_download_request_completion_is_not_the_automatic_check(controller, auto):
    auto.start()
    due = auto.next_due()
    auto.on_check_complete({"results": [], "errors": [], "queue_all": True})
    assert auto.next_due() == due


# 11
def test_completion_with_auto_check_off_arms_nothing(controller, auto):
    controller.config.set("gui.auto_check", False)
    auto.start()
    auto.on_check_progress({"current": 1, "total": 2})
    auto.on_check_complete({"results": [], "errors": []})
    assert auto.next_due() is None
    assert auto._due_timer.isActive() is False


# 12
def test_the_tick_runs_an_overdue_check(controller, auto, clock):
    _library(controller)
    auto.start()
    auto._on_tick()
    assert controller.worker.checks == []
    clock.at = NOW + timedelta(seconds=2)
    auto._on_tick()
    assert controller.worker.checks == []
    clock.at = NOW + timedelta(hours=5)   # the timer did not fire (the system slept)
    auto._on_tick()
    assert len(controller.worker.checks) == 1


def test_a_failing_slot_is_logged_not_raised(controller, auto, monkeypatch, caplog):
    def broken():
        raise RuntimeError("config broke")

    monkeypatch.setattr(auto, "_due", broken)
    auto._next_due = NOW
    auto._on_due_timer()
    auto._on_tick()
    assert sum(1 for r in caplog.records if r.exc_info) == 2


# 13
def test_check_now_starts(controller, auto):
    _library(controller)
    assert auto.check_now() == "started"
    assert len(controller.worker.checks) == 1
    assert auto.checking() is True


def test_check_now_while_checking_is_busy(controller, auto):
    _library(controller)
    auto.check_now()
    assert auto.check_now() == "busy"
    assert len(controller.worker.checks) == 1


def test_check_now_offline_asks_for_a_probe(controller, auto, calls):
    _library(controller)
    controller.network.is_online = False
    assert auto.check_now() == "offline"
    assert calls.count("network.force_recheck") == 1
    assert controller.worker.checks == []


def test_check_now_with_an_empty_library(controller, auto):
    assert auto.check_now() == "empty"
    assert controller.worker.checks == []


def test_check_now_while_closing(controller, auto):
    _library(controller)
    controller.closing = True
    assert auto.check_now() == "closing"
    assert controller.worker.checks == []


# 14
def test_reschedule_follows_the_settings(controller, auto):
    auto.start()
    controller.config.set("gui.auto_check", False)
    auto.reschedule()
    assert auto.next_due() is None
    assert auto._due_timer.isActive() is False

    controller.config.set("gui.auto_check", True)
    auto.reschedule()
    assert auto.next_due() == NOW + timedelta(seconds=3600)

    _last_check(controller, NOW - timedelta(minutes=30))
    controller.config.set("gui.auto_check_interval", 7200)
    auto.reschedule()
    assert auto.next_due() == NOW + timedelta(minutes=90)

    controller.config.set("gui.auto_check_interval", 600)
    auto.reschedule()
    assert auto.next_due() == NOW   # overdue: now


# 15
def test_stop_leaves_both_timers_inactive(controller, auto):
    auto.start()
    auto.stop()
    assert auto._due_timer.isActive() is False
    assert auto._tick.isActive() is False


def test_shutdown_stops_the_automatic_checks(controller, auto):
    controller.start()
    assert auto._tick.isActive()
    controller.shutdown()
    assert auto._due_timer.isActive() is False
    assert auto._tick.isActive() is False
    _library(controller)
    auto._due()
    assert controller.worker.checks == []


# 16
def test_through_the_bus_last_check_is_written_first(controller, auto, event_bus, clock):
    _library(controller)
    clock.at = datetime.now()
    event_bus.publish("check_progress", {"current": 1, "total": 1, "title": "M"})
    controller.pump.tick()
    assert auto.checking() is True
    event_bus.publish("check_complete", {"results": [], "errors": []})
    controller.pump.tick()
    assert auto.checking() is False
    last = datetime.fromisoformat(controller.state.get("last_check"))
    expected = last + timedelta(seconds=3600)
    assert abs((auto.next_due() - expected).total_seconds()) < 1


def test_network_recovery_through_the_controller_arms_the_check(controller, auto, event_bus):
    event_bus.publish("network_online", {})
    controller.pump.tick()
    assert auto.next_due() == NOW + timedelta(milliseconds=auto_mod.RECOVER_DELAY_MS)


# 17
def test_changed_is_emitted_on_each_state_change(controller, auto):
    recorder = Recorder()
    auto.changed.connect(recorder.hit)
    _library(controller)
    auto.start()                                       # armed
    auto.check_now()                                   # checking
    assert auto.check_now() == "busy"                  # no change
    auto.on_check_progress({"current": 1, "total": 2})
    auto.on_check_complete({"results": [], "errors": []})
    assert recorder.count == 4
