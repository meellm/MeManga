"""The controller's event pump, start and end of a run."""

from __future__ import annotations

import logging
import threading

import pytest

from memanga.gui.events import EventBus
from memanga.gui.quick.core import controller as controller_mod
from memanga.gui.quick.core.controller import AppController

from .conftest import FakeNetwork, FakeToasts, FakeTrackers, FakeWorker


class Clock:
    """A monotonic clock that advances ``step`` per call."""

    def __init__(self, step):
        self.now = 0.0
        self.step = step

    def __call__(self):
        self.now += self.step
        return self.now


def _build(config, state, events, calls, **kw):
    return AppController(config=config, state=state, events=events,
                         worker=FakeWorker(calls), network=FakeNetwork(calls),
                         trackers=FakeTrackers(calls), toasts=FakeToasts(), **kw)


# ── event pump ──────────────────────────────────────────────────────

def test_tick_delivers_published_events(controller, event_bus):
    seen = []
    event_bus.subscribe("x", lambda data: seen.append((data, threading.current_thread())))
    thread = threading.Thread(target=lambda: event_bus.publish("x", 1))
    thread.start()
    thread.join()
    assert controller.pump.tick() == 1
    assert seen == [(1, threading.main_thread())]


def test_tick_handles_at_most_the_cap(controller, event_bus):
    for n in range(EventBus.POLL_CAP + 5):
        event_bus.publish("x", n)
    assert controller.pump.tick() == EventBus.POLL_CAP
    assert controller.pump.tick() == 5


def test_drain_empties_the_queue(controller, event_bus):
    for n in range(EventBus.POLL_CAP * 2 + 3):
        event_bus.publish("x", n)
    assert controller.pump.drain() is True
    assert controller.pump.tick() == 0


def test_drain_gives_up_after_its_rounds(controller, event_bus):
    def again(_data):
        for _ in range(EventBus.POLL_CAP):
            event_bus.publish("loop", None)

    event_bus.subscribe("loop", again)
    event_bus.publish("loop", None)
    assert controller.pump.drain(3) is False


def test_tick_never_raises(controller, event_bus, monkeypatch, caplog):
    def broken():
        raise RuntimeError("poll broke")

    monkeypatch.setattr(event_bus, "poll", broken)
    with caplog.at_level(logging.ERROR, logger="memanga.gui.quick"):
        assert controller.pump.tick() == 0
    assert any(r.exc_info for r in caplog.records)


def test_pump_timer_interval(controller):
    controller.pump.start()
    assert controller.pump.running() is True
    assert controller.pump.interval_ms() == 100
    controller.pump.stop()
    assert controller.pump.running() is False


# ── start ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("enabled", [True, False])
def test_start_starts_the_network_only_when_enabled(controller, config, calls, enabled):
    config.set("gui.network_check", enabled)
    controller.start()
    assert controller.pump.running() is True
    assert ("network.start" in calls) is enabled


def test_start_twice_starts_once(controller, calls):
    controller.start()
    controller.start()
    assert calls.count("network.start") == 1


# ── shutdown ────────────────────────────────────────────────────────

def test_shutdown_order(controller, event_bus, calls):
    seen = []
    controller._subscribe("x", seen.append)
    controller.start()
    controller.shutdown()
    assert [c for c in calls if c != "network.start"] == [
        "stop_downloads", "trackers.shutdown", "worker.shutdown", "network.stop"]
    assert controller.pump.running() is False
    assert controller.closing is True
    event_bus.publish("x", 1)
    controller.pump.tick()
    assert seen == []


def test_shutdown_waits_for_owned_work(qapp, config, state, event_bus, calls, caplog):
    sleeps = []
    made = _build(config, state, event_bus, calls, sleep=sleeps.append,
                  monotonic=Clock(0.05))
    made.worker.jobs = [(1, 0), (0, 1), (0, 0)]
    with caplog.at_level(logging.WARNING, logger="memanga.gui.quick"):
        made.shutdown()
    assert sleeps == [controller_mod.SHUTDOWN_STEP_S] * 2
    assert not [r for r in caplog.records if r.levelno == logging.WARNING]


def test_shutdown_gives_up_after_the_wait(qapp, config, state, event_bus, calls, caplog):
    sleeps = []
    made = _build(config, state, event_bus, calls, sleep=sleeps.append,
                  monotonic=Clock(controller_mod.SHUTDOWN_WAIT_S / 4))
    made.worker.jobs = [(2, 1)]
    with caplog.at_level(logging.WARNING, logger="memanga.gui.quick"):
        made.shutdown()
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert warnings == ["Closing without waiting longer: 2 download(s) and 1 job(s) "
                        "still running"]
    assert calls[-3:] == ["trackers.shutdown", "worker.shutdown", "network.stop"]


def test_the_wait_for_jobs_has_no_limit(qapp, config, state, event_bus, calls):
    sleeps = []
    made = _build(config, state, event_bus, calls, sleep=sleeps.append,
                  monotonic=Clock(controller_mod.SHUTDOWN_WAIT_S * 2))
    made.worker.jobs = [(1, 0)]
    made.shutdown()
    made.worker.jobs = [(1, 0)] * 500 + [(0, 1)] * 500 + [(0, 0)]
    made.wait_for_jobs()
    assert sleeps == [controller_mod.SHUTDOWN_STEP_S] * 1000


@pytest.mark.parametrize("outlived", [True, False])
def test_what_late_work_changed_is_saved(qapp, config, state, event_bus, calls, monkeypatch, outlived):
    made = _build(config, state, event_bus, calls, sleep=lambda _s: None,
                  monotonic=Clock(controller_mod.SHUTDOWN_WAIT_S * 2))
    made.worker.jobs = [(0, int(outlived))]
    made.shutdown()
    made.worker.jobs = [(0, 0)]
    state.mark_chapter_read("Late", "7")
    config_saves = []
    monkeypatch.setattr(config, "flush_pending", lambda _timeout: config_saves.append(1) or True)
    made.wait_for_jobs()
    assert type(state)(state.config_dir).is_chapter_read("Late", "7") is outlived
    assert bool(config_saves) is outlived


def test_shutdown_twice_does_nothing_more(controller, calls):
    controller.shutdown()
    before = list(calls)
    controller.shutdown()
    assert calls == before


def test_a_failing_step_does_not_stop_the_shutdown(controller, calls, monkeypatch, caplog):
    def broken(*_args, **_kwargs):
        raise RuntimeError("tracker thread stuck")

    monkeypatch.setattr(controller.trackers, "shutdown", broken)
    with caplog.at_level(logging.ERROR, logger="memanga.gui.quick"):
        controller.shutdown()
    assert calls[-2:] == ["worker.shutdown", "network.stop"]
    assert any("stopping the trackers" in r.getMessage() for r in caplog.records)


def test_shutdown_saves_the_state(controller, state):
    from memanga.state import State

    state.add_notification("info", "kept at the end")
    controller.shutdown()
    again = State(config_dir=state.config_dir)
    assert [n["message"] for n in again.get_notifications()] == ["kept at the end"]


def test_shutdown_skips_the_save_when_the_state_did_not_load(controller, state, monkeypatch):
    def never():
        pytest.fail("a state that did not load is never written")

    state.load_error = "x"
    monkeypatch.setattr(state, "flush_pending", never)
    controller.shutdown()
    assert controller.closing is True


def test_toast_is_silent_while_closing(controller):
    controller.toast("one", "success")
    controller.closing = True
    controller.toast("two", "warning")
    assert controller.toasts.shown == [("one", "success")]


def test_shutdown_saves_the_settings(controller, config):
    from memanga.config import Config

    config.set("gui.max_concurrent_downloads", 3)
    config.save_later()
    controller.shutdown()
    assert config.save_pending is False
    assert Config(config_dir=config.config_dir).get("gui.max_concurrent_downloads") == 3
