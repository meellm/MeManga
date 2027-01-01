"""The periodic state save: a background write of the state in use, every
five seconds while running, stopped before the final save."""

from __future__ import annotations

import json
import logging
import threading

import pytest

WRITER = "memanga-state-save"


class _StateWrites:
    """Stands in for memanga.state.atomic_write_text and forwards to the
    real one, recording the thread of each call."""

    def __init__(self, real):
        self.real = real
        self.calls = []

    def threads(self):
        return [thread.name for thread, _text in self.calls]

    def join_writers(self):
        for thread, _text in self.calls:
            if thread is not threading.current_thread():
                thread.join(timeout=5)
                assert not thread.is_alive()

    def __call__(self, path, text, backup_path=None):
        self.calls.append((threading.current_thread(), text))
        return self.real(path, text, backup_path=backup_path)


@pytest.fixture
def writes(state, monkeypatch):
    """The state saved, then every state write recorded."""
    import memanga.state as state_mod

    assert state.flush_pending()
    spy = _StateWrites(state_mod.atomic_write_text)
    monkeypatch.setattr(state_mod, "atomic_write_text", spy)
    yield spy
    spy.join_writers()


def _memory(state):
    with state._lock:
        return json.loads(json.dumps(state._data, default=str))


def _on_disk(state):
    return json.loads(state.state_path.read_text(encoding="utf-8"))


# ── ported from tests/unit/gui/test_app_state_flush.py::TestPeriodicSave ──

def test_a_tick_writes_on_the_background_thread(controller, state, writes):
    assert writes.calls == []
    assert state._dirty is False
    state.searches.add("a tick")
    assert state._dirty is True

    controller.flush_tick()
    assert state.flush_pending() is True

    assert writes.threads() == [WRITER]
    assert _on_disk(state) == _memory(state)
    assert state._dirty is False


def test_a_tick_saves_the_current_state_object(controller, state, isolated_home,
                                               monkeypatch):
    from memanga.state import State

    old_ticks, new_ticks = [], []
    monkeypatch.setattr(state, "flush_later", lambda: old_ticks.append("tick") or False)
    controller.flush_tick()
    assert old_ticks == ["tick"]

    new = State(config_dir=isolated_home / "other")
    monkeypatch.setattr(new, "flush_later", lambda: new_ticks.append("tick") or False)
    controller.state = new
    try:
        controller.flush_tick()
    finally:
        controller.state = state

    assert old_ticks == ["tick"]
    assert new_ticks == ["tick"]


# ── the timer ───────────────────────────────────────────────────────

def test_flush_timer_runs_every_five_seconds_after_start(controller):
    timer = controller._flush_timer
    assert timer.isActive() is False
    controller.start()
    assert timer.isActive() is True
    assert timer.interval() == 5000
    assert timer.isSingleShot() is False


def test_shutdown_stops_the_flush_timer_before_the_final_save(controller, state,
                                                              monkeypatch):
    controller.start()
    active = []
    real = state.flush_pending

    def flush_pending(*args, **kwargs):
        active.append(controller._flush_timer.isActive())
        return real(*args, **kwargs)

    monkeypatch.setattr(state, "flush_pending", flush_pending)
    controller.shutdown()
    assert len(active) == 2
    assert active[-1] is False


def test_a_failing_tick_is_logged_not_raised(controller, state, monkeypatch, caplog):
    def broken():
        raise RuntimeError("writer could not start")

    monkeypatch.setattr(state, "flush_later", broken)
    with caplog.at_level(logging.ERROR, logger="memanga.gui.quick"):
        controller.flush_tick()
    assert any(r.exc_info for r in caplog.records)


def test_a_check_writes_nothing_on_the_window_thread(controller, config, state, writes,
                                                     monkeypatch):
    import memanga.config as config_mod

    threads = []
    real = config_mod.atomic_write_text
    entry = {"title": "M", "mode": "manual", "source": "mock.test", "url": "u",
             "external_threshold": "3"}
    config.set("manga", [entry])
    config.save()
    controller.start()
    monkeypatch.setattr(config_mod, "atomic_write_text", lambda *a, **k: (
        threads.append(threading.current_thread().name), real(*a, **k)))
    controller.on_check_complete({
        "results": [{"manga": entry, "chapters": [], "all_chapters": []}], "errors": []})
    assert len(state.get_check_history()) == 1
    assert threading.current_thread().name not in writes.threads()
    controller.flush_tick()
    assert state.flush_pending() is True and config.flush_pending() is True
    assert threading.current_thread().name not in writes.threads() + threads
    assert len(_on_disk(state)["check_history"]) == 1


def test_records_wait_for_the_tick_only_while_the_window_is_open(controller, state):
    def on_disk(chapter):
        return f'"{chapter}"' in state.state_path.read_text(encoding="utf-8")

    state.add_failed_chapter("M", "before", "src", "why")
    assert on_disk("before")
    controller.start()
    state.add_failed_chapter("M", "during", "src", "why")
    assert not on_disk("during")
    controller.shutdown()
    assert on_disk("during")
    state.add_failed_chapter("M", "after", "src", "why")
    assert on_disk("after")
