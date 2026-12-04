"""The window's state saves: the periodic save runs on a background
thread for the State in use, a reload writes the old state first, and a
close writes it before anything is stopped (refused when that fails) and
once more at the end (reported when that fails, and the close goes on).

State file writes go through a recording stand-in that can hold or fail
them; warnings are recorded instead of shown. No outcome depends on a
sleep: held writes wait on events and every wait is bounded.
"""

from __future__ import annotations

import errno
import json
import threading
from pathlib import Path

import pytest

WRITER = "memanga-state-save"
# A state value a warning must never show.
SEARCH_VALUE = "sentinel-search-query"


class _StateWrites:
    """Stands in for memanga.state.atomic_write_text and forwards to the
    real one. Records (thread, text) per call; a call number can be held
    on events, and every call fails while ``fail_all`` is set."""

    def __init__(self, real):
        self.real = real
        self.calls = []
        self.holds = {}
        self.fail_all = False

    def threads(self):
        return [thread.name for thread, _text in self.calls]

    def hold_call(self, number):
        entered, release = threading.Event(), threading.Event()
        self.holds[number] = (entered, release)
        return entered, release

    def join_writers(self):
        for thread, _text in self.calls:
            if thread is not threading.current_thread():
                thread.join(timeout=5)
                assert not thread.is_alive()

    def __call__(self, path, text, backup_path=None):
        from memanga.persist import SaveError
        self.calls.append((threading.current_thread(), text))
        number = len(self.calls)
        if number in self.holds:
            entered, release = self.holds[number]
            entered.set()
            assert release.wait(10), "the held write was never released"
        if self.fail_all:
            raise SaveError(Path(path), OSError(errno.ENOSPC,
                                                "No space left on device"))
        return self.real(path, text, backup_path=backup_path)


class _LockAttempts:
    """Wraps the state lock; ``attempted`` is set when the named thread
    calls acquire() on it (the save before and at close does)."""

    def __init__(self, inner, thread_name):
        self._inner = inner
        self._thread_name = thread_name
        self.attempted = threading.Event()

    def acquire(self, *args, **kwargs):
        if threading.current_thread().name == self._thread_name:
            self.attempted.set()
        return self._inner.acquire(*args, **kwargs)

    def release(self):
        return self._inner.release()

    def __enter__(self):
        return self._inner.__enter__()

    def __exit__(self, *exc):
        return self._inner.__exit__(*exc)


def _transaction_during_tracker_shutdown(window, monkeypatch, body):
    """After the real trackers.shutdown() (once), a thread named
    "transaction" enters state.writes_held() and runs ``body(lock)``
    inside it, ``lock`` being the state lock wrapped to report the main
    thread's attempt. Returns (started holder threads, errors)."""
    state = window.app_state
    trackers = window.trackers
    real_shutdown = trackers.shutdown
    main = threading.current_thread().name
    holders, errors = [], []

    def shutdown(*args, **kwargs):
        result = real_shutdown(*args, **kwargs)
        if not holders:
            lock = _LockAttempts(state._lock, main)
            state._lock = lock
            inside = threading.Event()

            def transaction():
                try:
                    with state.writes_held():
                        inside.set()
                        body(lock)
                except BaseException as exc:  # surfaced by the test
                    errors.append(exc)
            holder = threading.Thread(target=transaction, name="transaction")
            holders.append(holder)
            holder.start()
            assert inside.wait(5)
        return result
    monkeypatch.setattr(trackers, "shutdown", shutdown)
    return holders, errors


@pytest.fixture
def shown(monkeypatch):
    """The window's warnings, recorded instead of shown."""
    from memanga.gui import app as app_mod
    recorded = []

    class _Box:
        @staticmethod
        def warning(*args):
            recorded.append(args)
    monkeypatch.setattr(app_mod, "QMessageBox", _Box)
    return recorded


@pytest.fixture
def writes(app_window, shown, monkeypatch):
    """The window shown with its state saved, then every state write
    recorded. Writes work again and none is held at the end, so the
    window's own teardown close can finish."""
    import memanga.state as state_mod
    app_window.show()
    assert app_window.app_state.flush_pending()
    spy = _StateWrites(state_mod.atomic_write_text)
    monkeypatch.setattr(state_mod, "atomic_write_text", spy)
    yield spy
    spy.fail_all = False
    for _entered, release in spy.holds.values():
        release.set()
    spy.join_writers()


def _assert_running_and_saved(window, writes, shown):
    state = window.app_state
    assert window._flush_timer.isActive()
    assert window._flush_timer.interval() == 5000
    assert window.isVisible()
    assert not window.trackers._closed
    assert not getattr(window.worker, "_shutdown", False)
    assert state.load_error is None
    assert state._flusher is None
    assert state._dirty is False
    assert state._gen == state._written_gen
    assert writes.calls == []
    assert shown == []


def _memory(state):
    with state._lock:
        return json.loads(json.dumps(state._data, default=str))


def _on_disk(state):
    return json.loads(state.state_path.read_text(encoding="utf-8"))


def _assert_close_refused(window, shown, state_values):
    """Nothing of the close was done: the window works on, and the one
    warning names the file but none of *state_values* (values the test
    put in the state, captured before anything held it). Nothing here
    reads the state through its lock: another thread may hold it."""
    assert isinstance(state_values, tuple) and state_values
    assert window.isVisible()
    assert window._flush_timer.isActive()
    assert not window.trackers._closed
    assert not window._pages["reader"]._autosave_closed
    assert not getattr(window.worker, "_shutdown", False)
    assert len(shown) == 1
    parent, heading, text = shown[0]
    assert parent is window and heading == "MeManga"
    assert str(window.app_state.state_path) in text
    assert "close MeManga again" in text
    # Either cause, neither asserted: a task still using the state (the
    # save waited out its bound) or a failed save; the disk is named only
    # as something to check when it keeps happening.
    assert "could not finish saving" in text
    assert "another task was still using them, or the save failed" in text
    assert "MeManga stays open" in text
    assert "Wait a moment" in text
    assert ("If this keeps happening, check that the disk has space"
            in text)
    # No error text or state values.
    assert "No space" not in text
    for value in state_values:
        assert value not in text


class TestPeriodicSave:
    def test_a_tick_writes_on_the_background_thread(
            self, app_window, writes, shown):
        _assert_running_and_saved(app_window, writes, shown)
        state = app_window.app_state
        state.searches.add("a tick")
        assert state._dirty is True

        app_window._flush_timer.timeout.emit()
        assert state.flush_pending() is True

        assert writes.threads() == [WRITER]
        assert _on_disk(state) == _memory(state)
        assert state._dirty is False

    def test_a_tick_after_a_reload_saves_the_new_state(
            self, app_window, writes, shown, monkeypatch):
        _assert_running_and_saved(app_window, writes, shown)
        old = app_window.app_state
        old_ticks, new_ticks = [], []
        monkeypatch.setattr(old, "flush_later",
                            lambda: old_ticks.append("tick") or False)
        app_window._flush_timer.timeout.emit()
        assert old_ticks == ["tick"]

        assert app_window.reload_data() is True
        new = app_window.app_state
        assert new is not old
        monkeypatch.setattr(new, "flush_later",
                            lambda: new_ticks.append("tick") or False)
        app_window._flush_timer.timeout.emit()

        assert old_ticks == ["tick"]
        assert new_ticks == ["tick"]


class TestReload:
    def test_a_reload_writes_the_old_state_first(
            self, app_window, writes, shown):
        _assert_running_and_saved(app_window, writes, shown)
        old = app_window.app_state
        old.searches.add("before the reload")

        assert app_window.reload_data() is True

        new = app_window.app_state
        assert new is not old
        assert writes.threads() == [WRITER]
        assert old._flusher is None
        assert old._dirty is False
        assert new.get_recent_searches()[0] == "before the reload"
        assert new._dirty is False

    def test_a_reload_that_cannot_write_keeps_both_objects(
            self, app_window, writes, shown):
        _assert_running_and_saved(app_window, writes, shown)
        old_config, old = app_window.config, app_window.app_state
        old.searches.add("before the reload")
        writes.fail_all = True

        assert app_window.reload_data() is False

        assert app_window.config is old_config
        assert app_window.app_state is old
        assert old._dirty is True
        assert old._flusher is None
        assert writes.threads() == [WRITER]
        assert shown == []

        writes.fail_all = False
        assert app_window.reload_data() is True
        new = app_window.app_state
        assert new is not old
        assert new.get_recent_searches()[0] == "before the reload"
        assert old._flusher is None


class TestClose:
    def test_a_failed_save_keeps_the_window_open_and_close_retries(
            self, app_window, writes, shown):
        _assert_running_and_saved(app_window, writes, shown)
        state = app_window.app_state
        state.searches.add(SEARCH_VALUE)
        writes.fail_all = True

        assert app_window.close() is False

        _assert_close_refused(app_window, shown, (SEARCH_VALUE,))
        assert state._dirty is True
        assert state._flusher is None
        assert writes.threads() == [WRITER]

        writes.fail_all = False
        assert app_window.close() is True
        assert not app_window.isVisible()
        assert len(shown) == 1
        assert _on_disk(state) == _memory(state)
        assert state._dirty is False
        assert state._flusher is None
        assert writes.threads() == [WRITER, WRITER]
        writes.join_writers()

    def test_a_hung_save_keeps_the_window_open_and_close_retries(
            self, app_window, writes, shown, monkeypatch):
        import memanga.state as state_mod
        _assert_running_and_saved(app_window, writes, shown)
        monkeypatch.setattr(state_mod, "FLUSH_TIMEOUT", 0.2)
        state = app_window.app_state
        state.searches.add(SEARCH_VALUE)
        entered, release = writes.hold_call(1)

        assert app_window.close() is False

        assert entered.wait(5)
        # The writer holds the write lock inside its held write.
        _assert_close_refused(app_window, shown, (SEARCH_VALUE,))
        flusher = state._flusher
        assert flusher is not None and flusher.is_alive()
        release.set()
        flusher.join(timeout=5)
        assert not flusher.is_alive()

        assert app_window.close() is True
        assert not app_window.isVisible()
        assert len(shown) == 1
        assert writes.threads() == [WRITER]
        assert _on_disk(state) == _memory(state)
        assert state._dirty is False

    def test_a_state_that_could_not_be_loaded_closes_without_writing(
            self, app_window, writes, shown):
        from memanga.schema import SCHEMA_VERSION_KEY
        _assert_running_and_saved(app_window, writes, shown)
        path = app_window.app_state.state_path
        newer = json.dumps({SCHEMA_VERSION_KEY: 99, "manga": {}})
        path.write_text(newer, encoding="utf-8")
        assert app_window.reload_data() is True
        state = app_window.app_state
        assert state.load_error
        state.searches.add("never written")
        assert state._dirty is True

        assert app_window.close() is True

        assert not app_window.isVisible()
        assert shown == []
        assert writes.calls == []
        assert path.read_text(encoding="utf-8") == newer
        assert app_window.worker._shutdown

    def test_a_failure_only_in_the_final_save_is_reported_and_closes(
            self, app_window, writes, shown, monkeypatch):
        _assert_running_and_saved(app_window, writes, shown)
        state = app_window.app_state
        state.searches.add("before the close")
        trackers = app_window.trackers
        real_shutdown = trackers.shutdown
        stopped = []

        def shutdown(*args, **kwargs):
            result = real_shutdown(*args, **kwargs)
            if not stopped:
                # A completion recorded while the trackers stop; its write
                # is the one that fails.
                stopped.append(True)
                state.searches.add("while closing")
                writes.fail_all = True
            return result
        monkeypatch.setattr(trackers, "shutdown", shutdown)

        assert app_window.close() is True

        assert stopped == [True]
        assert not app_window.isVisible()
        assert app_window.worker._shutdown
        assert not app_window._flush_timer.isActive()
        assert trackers._closed
        assert app_window._pages["reader"]._autosave_closed
        assert len(shown) == 1
        parent, heading, text = shown[0]
        assert parent is app_window and heading == "MeManga"
        assert str(state.state_path) in text
        assert "MeManga closes now" in text
        # The save before the shutdown holds the earlier change; the last
        # one is not on disk (the recorded risk of this late failure).
        assert writes.threads() == [WRITER, WRITER]
        assert _on_disk(state)["search_history"] == ["before the close"]
        assert state._dirty is True
        assert state._flusher is None


class TestCloseWaitsForTransactions:
    """A save or a tracker transaction holding the state on another
    thread looks saved, yet the close waits for it: refused before
    anything stops when it outlasts the bound, reported at the final
    save."""

    def test_a_transaction_holding_the_state_refuses_the_close(
            self, app_window, writes, shown, monkeypatch):
        import memanga.state as state_mod
        _assert_running_and_saved(app_window, writes, shown)
        state = app_window.app_state
        # A known value, saved before anything holds the state (default
        # bound), so the warning's no-values check has one to look for.
        state.searches.add(SEARCH_VALUE)
        assert state.flush_pending() is True
        assert writes.threads() == [WRITER]
        assert _on_disk(state)["search_history"] == [SEARCH_VALUE]
        assert state._dirty is False
        monkeypatch.setattr(state_mod, "FLUSH_TIMEOUT", 0.2)
        inside, leave = threading.Event(), threading.Event()
        errors = []

        def transaction():
            try:
                with state.writes_held():
                    inside.set()
                    assert leave.wait(10)
            except BaseException as exc:  # surfaced by the test
                errors.append(exc)

        holder = threading.Thread(target=transaction, name="transaction")
        holder.start()
        try:
            # From here until the release, nothing reads the state
            # through its lock: the holder has it.
            assert inside.wait(5)
            assert state._dirty is False

            assert app_window.close() is False

            _assert_close_refused(app_window, shown, (SEARCH_VALUE,))
            assert state._flusher is None
            assert writes.threads() == [WRITER]  # nothing written since
        finally:
            leave.set()
            holder.join(timeout=5)
        assert not holder.is_alive()
        assert errors == []

        assert app_window.close() is True
        assert not app_window.isVisible()
        assert len(shown) == 1
        assert app_window.worker._shutdown
        assert writes.threads() == [WRITER]

    def test_the_final_save_waits_for_a_transaction_begun_while_closing(
            self, app_window, writes, shown, monkeypatch):
        _assert_running_and_saved(app_window, writes, shown)
        state = app_window.app_state

        def body(lock):
            # Changes and saves only once the final save waits for it.
            assert lock.attempted.wait(10)
            state.searches.add("while closing")
            state.save()
        holders, errors = _transaction_during_tracker_shutdown(
            app_window, monkeypatch, body)

        assert app_window.close() is True

        assert len(holders) == 1
        holders[0].join(timeout=5)
        assert not holders[0].is_alive()
        assert errors == []
        assert shown == []
        assert not app_window.isVisible()
        assert app_window.worker._shutdown
        assert writes.threads() == ["transaction"]
        assert _on_disk(state)["search_history"] == ["while closing"]
        assert state._dirty is False

    def test_the_final_save_gives_up_on_a_transaction_that_outlasts_it(
            self, app_window, writes, shown, monkeypatch):
        import memanga.state as state_mod
        _assert_running_and_saved(app_window, writes, shown)
        monkeypatch.setattr(state_mod, "FLUSH_TIMEOUT", 0.2)
        state = app_window.app_state
        leave = threading.Event()

        def body(lock):
            assert leave.wait(10)
        holders, errors = _transaction_during_tracker_shutdown(
            app_window, monkeypatch, body)

        try:
            assert app_window.close() is True

            assert len(holders) == 1
            assert holders[0].is_alive()
            assert not app_window.isVisible()
            assert app_window.worker._shutdown
            assert not app_window._flush_timer.isActive()
            assert app_window.trackers._closed
            assert len(shown) == 1
            parent, heading, text = shown[0]
            assert parent is app_window and heading == "MeManga"
            assert str(state.state_path) in text
            assert "MeManga closes now" in text
            assert writes.calls == []
            assert state._flusher is None
        finally:
            leave.set()
            for holder in holders:
                holder.join(timeout=5)
        assert not holders[0].is_alive()
        assert errors == []
