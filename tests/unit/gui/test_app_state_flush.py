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
# A settings value a warning must never show.
SETTING_VALUE = "sentinel-setting-value"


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
def decisions():
    """Answers to the close question, in order: True for "Close without
    saving". When none is left the user keeps MeManga open (the default,
    also what Esc or closing the box gives)."""
    return []


@pytest.fixture
def shown(monkeypatch, decisions):
    """The window's warnings and close questions, recorded instead of
    shown, each as (parent, heading, text)."""
    from memanga.gui import app as app_mod
    recorded = []

    class _Box:
        @staticmethod
        def warning(*args):
            recorded.append(args)

    def ask(parent, heading, text):
        recorded.append((parent, heading, text))
        return decisions.pop(0) if decisions else False
    monkeypatch.setattr(app_mod, "QMessageBox", _Box)
    monkeypatch.setattr(app_mod, "ask_close_without_saving", ask)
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
    # The other choice and what it risks.
    assert ("If you close without saving, MeManga closes now and those "
            "changes may be lost") in text
    # No error text or state values.
    assert "No space" not in text
    for value in state_values:
        assert value not in text


class _ConfigWrites:
    """Stands in for memanga.config.atomic_write_text: every config.yaml
    write fails while ``fail`` is set, and is forwarded otherwise."""

    def __init__(self, monkeypatch):
        from memanga import config as config_mod
        self._real = config_mod.atomic_write_text
        self.fail = False
        self.calls = 0
        monkeypatch.setattr(config_mod, "atomic_write_text", self)

    def __call__(self, path, text, *args, **kwargs):
        self.calls += 1
        if self.fail:
            raise OSError(28, "No space left on device")
        return self._real(path, text, *args, **kwargs)


def _assert_settings_refused(window, shown, config_values):
    """The settings question was asked once, and nothing of the close was
    done: the window works on."""
    assert isinstance(config_values, tuple) and config_values
    assert window.isVisible()
    assert window._flush_timer.isActive()
    assert not window.trackers._closed
    assert not window._pages["reader"]._autosave_closed
    assert not getattr(window.worker, "_shutdown", False)
    assert len(shown) == 1
    parent, heading, text = shown[0]
    assert parent is window and heading == "MeManga"
    assert str(window.config.config_path) in text
    assert "MeManga stays open" in text
    assert "close MeManga again" in text
    assert ("If you close without saving, MeManga closes now and those "
            "settings may be lost") in text
    assert "No space" not in text
    for value in config_values:
        assert value not in text


def _assert_closed_completely(window):
    """The whole close ran: nothing is left half stopped."""
    assert not window.isVisible()
    assert window._pages["reader"]._autosave_closed
    assert window.trackers._closed
    assert not window._flush_timer.isActive()
    assert window.worker._shutdown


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
        assert "may already have been moved" not in text  # removal is off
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


class TestCloseWithoutSaving:
    """Each refusal before the close asks once. Keeping MeManga open (the
    default, and what Esc or closing the box gives) leaves the window
    open and working; "Close without saving" goes on with the whole
    close, without asking the same question again."""

    def test_a_failed_settings_save_keeps_the_window_open_by_default(
            self, app_window, writes, shown, decisions, monkeypatch):
        _assert_running_and_saved(app_window, writes, shown)
        config = app_window.config
        config_writes = _ConfigWrites(monkeypatch)
        config_writes.fail = True
        config.set("test.marker", SETTING_VALUE)
        config.save_later()

        assert app_window.close() is False

        _assert_settings_refused(app_window, shown, (SETTING_VALUE,))
        assert config.save_pending
        assert writes.calls == []  # the state's save was never reached
        assert decisions == []

        config_writes.fail = False
        assert app_window.close() is True
        _assert_closed_completely(app_window)
        assert len(shown) == 1
        assert not config.save_pending
        import yaml
        stored = yaml.safe_load(config.config_path.read_text(encoding="utf-8"))
        assert stored["test"]["marker"] == SETTING_VALUE

    def test_closing_without_saving_the_settings_goes_on_with_the_close(
            self, app_window, writes, shown, decisions, monkeypatch):
        _assert_running_and_saved(app_window, writes, shown)
        config = app_window.config
        state = app_window.app_state
        state.searches.add(SEARCH_VALUE)
        config_writes = _ConfigWrites(monkeypatch)
        config_writes.fail = True
        config.set("test.marker", SETTING_VALUE)
        config.save_later()
        decisions.append(True)

        assert app_window.close() is True

        assert decisions == []
        assert len(shown) == 1  # asked once; no state box, no warning
        parent, heading, text = shown[0]
        assert parent is app_window and heading == "MeManga"
        assert str(config.config_path) in text
        assert SETTING_VALUE not in text
        _assert_closed_completely(app_window)
        # The close went on: the state was still saved.
        assert writes.threads() == [WRITER]
        assert _on_disk(state)["search_history"] == [SEARCH_VALUE]
        assert state._dirty is False
        # The settings were not.
        assert config.save_pending
        config_writes.fail = False

    def test_closing_without_saving_the_state_goes_on_with_the_close(
            self, app_window, writes, shown, decisions):
        _assert_running_and_saved(app_window, writes, shown)
        state = app_window.app_state
        state.searches.add(SEARCH_VALUE)
        writes.fail_all = True
        decisions.append(True)

        assert app_window.close() is True

        assert decisions == []
        _assert_closed_completely(app_window)
        # Asked once, then the final save tried once more and failed.
        assert len(shown) == 2
        parent, heading, question = shown[0]
        assert parent is app_window and heading == "MeManga"
        assert "could not finish saving" in question
        assert ("If you close without saving, MeManga closes now and those "
                "changes may be lost") in question
        parent, heading, final = shown[1]
        assert parent is app_window and heading == "MeManga"
        assert str(state.state_path) in final
        assert "as you chose; those changes may be lost" in final
        assert "the changes made before closing were saved" not in final
        for text in (question, final):
            assert SEARCH_VALUE not in text and "No space" not in text
        assert writes.threads() == [WRITER, WRITER]
        assert state._dirty is True
        if state.state_path.exists():
            assert SEARCH_VALUE not in state.state_path.read_text(
                encoding="utf-8")

    def test_the_close_question_keeps_memanga_open_unless_asked_to_close(
            self, app_window, monkeypatch):
        # The real box, without its modal loop: exec() presses Esc (the
        # escape button) the first time and "Close without saving" the
        # second, as a user would.
        from PySide6.QtWidgets import QMessageBox
        from memanga.gui import app as app_mod
        keep, close = app_mod.KEEP_OPEN_LABEL, app_mod.CLOSE_UNSAVED_LABEL
        assert app_mod.QMessageBox is QMessageBox
        seen = []
        presses = ["Esc", close]

        def exec_(box):
            buttons = {button.text(): button for button in box.buttons()}
            seen.append((box.windowTitle(), box.text(), box.icon(),
                         sorted(buttons), box.defaultButton().text(),
                         box.escapeButton().text()))
            press = presses.pop(0)
            target = (box.escapeButton() if press == "Esc"
                      else buttons[press])
            target.click()
            return 0
        monkeypatch.setattr(QMessageBox, "exec", exec_)

        assert app_mod.ask_close_without_saving(
            app_window, "MeManga", "Could not save.") is False
        assert app_mod.ask_close_without_saving(
            app_window, "MeManga", "Could not save.") is True

        expected = ("MeManga", "Could not save.", QMessageBox.Icon.Warning,
                    sorted([keep, close]), keep, keep)
        assert seen == [expected, expected]
        assert presses == []


class TestRemoveAfterReadAtClose:
    """A finished chapter waiting for remove-after-read is moved to the
    trash at close only when the state that records the move can be
    saved. Closing without saving the state keeps the file where the
    saved state says it is."""

    @staticmethod
    def _finished_chapter(app_window, qapp, qtbot, sample_manga, make_cbz):
        """Remove-after-read on, a downloaded chapter read to its end:
        its removal waits for the reader to let go of it. The state is
        then saved, so the saved record is known."""
        app_window.config.set("reader.remove_after_read", True)
        app_window.config.set("manga", [sample_manga])
        title = sample_manga["title"]
        dl = Path(app_window.config.download_dir) / title
        dl.mkdir(parents=True, exist_ok=True)
        artifact = dl / f"{title} - Chapter 1.cbz"
        artifact.write_bytes(make_cbz(pages=20, name="ch1.cbz").read_bytes())
        app_window.app_state.add_downloaded_chapter(title, "1")
        app_window.show_page("reader", manga=sample_manga, chapter="1")
        qapp.processEvents()
        reader = app_window._pages["reader"]
        qtbot.waitUntil(lambda: not reader._page_loader.has_pending(),
                        timeout=10000)
        bar = reader._scroll.verticalScrollBar()
        assert bar.maximum() > 0
        bar.setValue(bar.maximum())
        qapp.processEvents()
        qtbot.waitUntil(lambda: not reader._page_loader.has_pending(),
                        timeout=10000)
        state = app_window.app_state
        assert state.is_chapter_read(title, "1")
        assert reader._pending_removal == (title, "1", artifact)
        assert state.flush_pending() is True
        return reader, title, artifact

    @staticmethod
    def _trash_moves(monkeypatch):
        """Forwarding spy on the trash move: every path moved."""
        from memanga.gui import trash as trash_mod
        real = trash_mod.move_to_trash
        moved = []

        def move(path):
            moved.append(path)
            return real(path)
        monkeypatch.setattr(trash_mod, "move_to_trash", move)
        return moved

    @staticmethod
    def _saved(app_window):
        from memanga.state import State
        return State(app_window.config.config_dir)

    @staticmethod
    def _finished_with_one_queued(app_window, qapp, qtbot, sample_manga,
                                  make_cbz, monkeypatch):
        """Chapter 1 read to its end and left while a page decode still
        reads its file, so its removal is queued with the retry timer
        running; then chapter 2 read to its end, so its removal is
        pending. The state is then saved. Returns (reader, title, the two
        files, the gate holding the chapter 1 decode)."""
        from memanga.gui.pages import reader_pages
        app_window.config.set("reader.remove_after_read", True)
        app_window.config.set("manga", [sample_manga])
        title = sample_manga["title"]
        dl = Path(app_window.config.download_dir) / title
        dl.mkdir(parents=True, exist_ok=True)
        files = []
        for chapter in ("1", "2"):
            path = dl / f"{title} - Chapter {chapter}.cbz"
            path.write_bytes(make_cbz(pages=20, name=f"ch{chapter}.cbz")
                             .read_bytes())
            app_window.app_state.add_downloaded_chapter(title, chapter)
            files.append(path)
        app_window.show_page("reader", manga=sample_manga, chapter="1")
        qapp.processEvents()
        reader = app_window._pages["reader"]

        def settle():
            qtbot.waitUntil(lambda: not reader._page_loader.has_pending(),
                            timeout=10000)

        def read_to_end():
            qapp.processEvents()
            settle()
            bar = reader._scroll.verticalScrollBar()
            assert bar.maximum() > 0
            bar.setValue(bar.maximum())
            qapp.processEvents()
            settle()
        read_to_end()
        assert reader._pending_removal == (title, "1", files[0])
        # The next chapter 1 decode waits (once) inside the decode,
        # holding the file; other decodes, chapter 2's, go on.
        real_decode = reader_pages.decode_page
        started, gate = threading.Event(), threading.Event()
        armed = [True]
        arm_lock = threading.Lock()

        def decode(ref, *args, **kwargs):
            if ref.source == files[0]:
                with arm_lock:
                    hold, armed[0] = armed[0], False
                if hold:
                    started.set()
                    gate.wait(30)
            return real_decode(ref, *args, **kwargs)
        monkeypatch.setattr(reader_pages, "decode_page", decode)
        monkeypatch.setattr(reader, "REMOVAL_WAIT_S", 0.2)
        reader._zoom_out()  # smaller rasters: chapter 1 is decoded again
        qtbot.waitUntil(started.is_set, timeout=5000)
        reader._go_next_chapter()
        assert reader._chapter == "2"
        assert reader._removal_queue == [(title, "1", files[0])]
        assert reader._removal_timer.isActive()
        read_to_end()
        assert reader._pending_removal == (title, "2", files[1])
        assert reader._removal_queue == [(title, "1", files[0])]
        assert reader._removal_timer.isActive()
        assert app_window.app_state.flush_pending() is True
        return reader, title, files, gate

    def test_closing_without_saving_the_state_keeps_the_finished_chapter(
            self, app_window, qapp, qtbot, sample_manga, make_cbz, writes,
            shown, decisions, monkeypatch):
        _assert_running_and_saved(app_window, writes, shown)
        reader, title, files, gate = self._finished_with_one_queued(
            app_window, qapp, qtbot, sample_manga, make_cbz, monkeypatch)
        try:
            state = app_window.app_state
            notes = list(state.get_notifications())
            moved = self._trash_moves(monkeypatch)
            # After the last save: writes fail, then a real change, so the
            # save before the close has something to write and is refused.
            writes.fail_all = True
            state.searches.add(SEARCH_VALUE)
            assert state._dirty is True
            assert state._gen != state._written_gen
            assert state._flusher is None
            assert not reader._page_loader._closed
            assert not reader._indexer.closed
            written = len(writes.calls)
            decisions.append(True)

            assert app_window.close() is True

            # The question was asked (the refused save) and answered.
            assert decisions == []
            assert writes.threads()[written:] == [WRITER, WRITER]
            _assert_closed_completely(app_window)
            assert len(shown) == 2  # the question, then the final warning
            assert "could not finish saving" in shown[0][2]
            assert "as you chose; those changes may be lost" in shown[1][2]
            # Nothing moved, neither the pending nor the queued chapter:
            # the files are where the saved state records them.
            assert moved == []
            assert all(path.exists() for path in files)
            saved = self._saved(app_window)
            for chapter in ("1", "2"):
                assert state.is_chapter_downloaded(title, chapter)
                assert saved.is_chapter_downloaded(title, chapter)
            # The change that could not be saved is the one lost.
            assert SEARCH_VALUE in state.get_recent_searches()
            assert SEARCH_VALUE not in saved.get_recent_searches()
            # No removal bookkeeping or notice ("Couldn't move" for the
            # queued one included), and nothing left to run it.
            assert state.get_notifications() == notes
            assert reader._pending_removal is None
            assert reader._removal_queue == []
            assert not reader._removal_timer.isActive()
            # The workers and timers of the reader were stopped all the same.
            assert reader._page_loader._closed
            assert reader._indexer.closed
            assert not reader._fill_timer.isActive()
            assert not reader._body_disposer._timer.isActive()
            assert not reader._chrome_prebuild_timer.isActive()
            assert not reader._opening_timer.isActive()
            assert reader._open_job is None
            assert reader._autosave_closed
            reader._finish_pending_removal()
            reader._retry_pending_removals()
            assert moved == []
            assert all(path.exists() for path in files)
        finally:
            gate.set()
            writes.fail_all = False

    def test_a_close_that_saves_the_state_removes_the_chapter_once(
            self, app_window, qapp, qtbot, sample_manga, make_cbz, writes,
            shown, monkeypatch):
        _assert_running_and_saved(app_window, writes, shown)
        reader, title, artifact = self._finished_chapter(
            app_window, qapp, qtbot, sample_manga, make_cbz)
        moved = self._trash_moves(monkeypatch)

        assert app_window.close() is True

        _assert_closed_completely(app_window)
        assert shown == []
        assert moved == [artifact]
        assert not artifact.exists()
        saved = self._saved(app_window)
        assert not saved.is_chapter_downloaded(title, "1")
        assert saved.is_chapter_read(title, "1")
        assert reader._pending_removal is None
        assert reader._removal_queue == []

    def test_closing_without_saving_the_settings_still_removes_the_chapter(
            self, app_window, qapp, qtbot, sample_manga, make_cbz, writes,
            shown, decisions, monkeypatch):
        # The state is saved: the removal it records is kept.
        _assert_running_and_saved(app_window, writes, shown)
        reader, title, artifact = self._finished_chapter(
            app_window, qapp, qtbot, sample_manga, make_cbz)
        moved = self._trash_moves(monkeypatch)
        config_writes = _ConfigWrites(monkeypatch)
        config_writes.fail = True
        app_window.config.set("test.marker", SETTING_VALUE)
        app_window.config.save_later()
        decisions.append(True)

        assert app_window.close() is True

        assert decisions == []
        _assert_closed_completely(app_window)
        assert len(shown) == 1  # the settings question only
        assert moved == [artifact]
        assert not artifact.exists()
        assert not self._saved(app_window).is_chapter_downloaded(title, "1")
        config_writes.fail = False

    def test_a_failed_final_save_after_a_removal_says_the_chapter_may_be_gone(
            self, app_window, qapp, qtbot, sample_manga, make_cbz, writes,
            shown, monkeypatch):
        # The save before the close works and the reader moves the
        # finished chapter; only the final save, which would record that,
        # fails. The close goes on (the retained risk), and the warning
        # says plainly that the chapter may be gone although the record
        # was not saved.
        from memanga.gui import trash as trash_mod
        _assert_running_and_saved(app_window, writes, shown)
        reader, title, artifact = self._finished_chapter(
            app_window, qapp, qtbot, sample_manga, make_cbz)
        state = app_window.app_state
        assert state._dirty is False
        moved = self._trash_moves(monkeypatch)
        trackers = app_window.trackers
        real_shutdown = trackers.shutdown
        at_shutdown = []

        def shutdown(*args, **kwargs):
            result = real_shutdown(*args, **kwargs)
            if not at_shutdown:
                # After the reader's shutdown: what it did, then the fault.
                at_shutdown.append((list(moved), state._dirty))
                writes.fail_all = True
            return result
        monkeypatch.setattr(trackers, "shutdown", shutdown)
        written = len(writes.calls)

        assert app_window.close() is True

        assert at_shutdown == [([artifact], True)]
        assert writes.threads()[written:] == [WRITER]  # the final save
        _assert_closed_completely(app_window)
        assert len(shown) == 1  # no question: the first save worked
        parent, heading, text = shown[0]
        assert parent is app_window and heading == "MeManga"
        assert str(state.state_path) in text
        assert "MeManga closes now" in text
        assert (f"A finished chapter may already have been moved to the "
                f"{trash_mod.trash_name()} while closing") in text
        assert "may still list it as downloaded" in text
        assert "as you chose" not in text
        assert moved == [artifact]
        assert not artifact.exists()
        # The risk the warning states: the saved record still lists it.
        assert self._saved(app_window).is_chapter_downloaded(title, "1")
        writes.fail_all = False
