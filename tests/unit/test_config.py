"""Tests for memanga.config.Config — dotted-key get/set, manga list
mutation, app-password keyring helpers, persistence round-trips."""

from __future__ import annotations

import sys
import threading
import time
from types import SimpleNamespace

import pytest


class TestConfigBasics:
    def test_get_returns_default_for_unknown_key(self, config):
        assert config.get("nope.nothing.here", "fallback") == "fallback"

    def test_set_then_get(self, config):
        config.set("delivery.output_format", "epub")
        assert config.get("delivery.output_format") == "epub"

    def test_mangadex_original_is_default_and_choice_persists(self, config):
        assert config.get("mangadex.data_saver") is False
        assert config.get("mangadex.removed_group_ids") == []
        config.set("mangadex.data_saver", True)
        config.set("mangadex.removed_group_ids", ["group-1"])
        config.save()
        config.reload()
        assert config.get("mangadex.data_saver") is True
        assert config.get("mangadex.removed_group_ids") == ["group-1"]

    def test_dotted_key_creates_nested(self, config):
        config.set("a.b.c", 42)
        assert config.get("a.b.c") == 42
        # Top-level nested dicts should also be readable directly.
        a = config.get("a")
        assert a == {"b": {"c": 42}}


class TestConfigLocking:
    """Issue #246: set() and reset() mutate under the same lock as save()."""

    @staticmethod
    def _blocks_until_lock_released(config, action):
        import threading
        config._lock.acquire()
        worker = threading.Thread(target=action, daemon=True)
        try:
            worker.start()
            worker.join(0.3)
            assert worker.is_alive(), "ran without taking the config lock"
        finally:
            config._lock.release()
        worker.join(5)
        assert not worker.is_alive()

    def test_set_waits_for_lock(self, config):
        self._blocks_until_lock_released(
            config, lambda: config.set("gui.sort_by", "status"))
        assert config.get("gui.sort_by") == "status"

    def test_reset_waits_for_lock(self, config):
        config.set("gui.sort_by", "status")
        self._blocks_until_lock_released(config, config.reset)
        assert config.get("gui.sort_by") == "title"
        config.reload()
        assert config.get("gui.sort_by") == "title"


# ── Config.save_later / flush_pending ────────────────────────────────────


class _Writes:
    """Stands in for memanga.config.atomic_write_text. Records every
    config write as (thread name, monotonic time, text); holds the next
    writes inside the call until released (hold_next); fails while
    ``fail`` is set, and the next ``fail_next`` writes once each."""

    def __init__(self, real):
        import threading
        self._real = real
        self.calls = []
        self.fail = False
        self.fail_next = 0
        self._holds = []
        self._made = []
        self._lock = threading.Lock()

    def hold_next(self):
        import threading
        hold = (threading.Event(), threading.Event())
        with self._lock:
            self._holds.append(hold)
            self._made.append(hold)
        return hold

    def release_all(self):
        for _entered, release in self._made:
            release.set()

    def threads(self):
        return [name for name, _at, _text in self.calls]

    def __call__(self, path, text, *args, **kwargs):
        import threading
        import time
        with self._lock:
            hold = self._holds.pop(0) if self._holds else None
            self.calls.append((threading.current_thread().name,
                               time.monotonic(), text))
        if hold is not None:
            hold[0].set()
            assert hold[1].wait(10), "a held write was never released"
        with self._lock:
            failing = self.fail or self.fail_next > 0
            if not self.fail and self.fail_next > 0:
                self.fail_next -= 1
        if failing:
            raise OSError(28, "No space left on device")
        return self._real(path, text, *args, **kwargs)


@pytest.fixture
def writes(monkeypatch):
    from memanga import config as config_mod
    spy = _Writes(config_mod.atomic_write_text)
    monkeypatch.setattr(config_mod, "atomic_write_text", spy)
    yield spy
    spy.release_all()


@pytest.fixture
def delay(monkeypatch):
    """Sets SAVE_LATER_DELAY (seconds) for the test."""
    from memanga import config as config_mod

    def set_delay(seconds):
        monkeypatch.setattr(config_mod, "SAVE_LATER_DELAY", seconds)
    return set_delay


def _on_disk(cfg, key):
    import yaml
    data = yaml.safe_load(cfg.config_path.read_text(encoding="utf-8"))
    for part in key.split("."):
        data = data.get(part) if isinstance(data, dict) else None
    return data


def _wait_for(condition, timeout=5.0):
    import time
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, "condition not met in time"
        time.sleep(0.005)


class TestSaveLater:
    """A save_later request is written a moment later on a worker thread.
    Saves publish in snapshot order, a request is never dropped silently,
    a failure is never retried in a loop, and an unloaded config is never
    written."""

    WRITER = "memanga-config-save"

    def test_requests_are_written_once_after_the_delay(
            self, config, writes, delay):
        import time
        delay(0.3)
        start = time.monotonic()
        config.set("test.first", "one")
        config.save_later()
        config.set("test.second", "two")
        config.save_later()
        assert config.save_pending
        _wait_for(lambda: not config.save_pending and config._writer is None)
        assert writes.threads() == [self.WRITER]
        assert writes.calls[0][1] - start >= 0.3
        assert _on_disk(config, "test.first") == "one"
        assert _on_disk(config, "test.second") == "two"

    def test_the_due_time_comes_from_the_first_request(
            self, config, writes, delay):
        delay(60)
        config.set("test.value", "one")
        config.save_later()
        due = config._due
        config.set("test.value", "two")
        config.save_later()
        assert config._due == due
        assert writes.calls == []
        assert config.flush_pending()

    def test_a_save_covers_the_waiting_requests(self, config, writes, delay):
        import threading
        delay(60)
        config.set("test.value", "one")
        config.save_later()
        config.save()
        assert not config.save_pending
        assert writes.threads() == [threading.current_thread().name]
        assert config.flush_pending()
        assert config._writer is None
        assert len(writes.calls) == 1
        assert _on_disk(config, "test.value") == "one"

    def test_flush_writes_at_once(self, config, writes, delay):
        import time
        delay(60)
        config.set("test.value", "one")
        config.save_later()
        start = time.monotonic()
        assert config.flush_pending() is True
        assert time.monotonic() - start < 5
        assert writes.threads() == [self.WRITER]
        assert not config.save_pending and config._writer is None
        assert _on_disk(config, "test.value") == "one"

    def test_flush_with_nothing_waiting_writes_nothing(self, config, writes):
        assert config.flush_pending() is True
        assert writes.calls == []
        assert config._writer is None

    def test_a_request_during_a_write_is_written_after_it(
            self, config, writes, delay):
        delay(0.01)
        entered, release = writes.hold_next()
        config.set("test.first", "first-value")
        config.save_later()
        assert entered.wait(5)
        config.set("test.second", "second-value")
        config.save_later()
        assert config.save_pending
        release.set()
        assert config.flush_pending()
        assert len(writes.calls) == 2
        assert "second-value" not in writes.calls[0][2]
        assert "second-value" in writes.calls[1][2]
        assert _on_disk(config, "test.second") == "second-value"

    def test_a_newer_save_is_not_undone_by_a_held_background_write(
            self, config, writes, delay):
        import threading
        delay(0.01)
        entered, release = writes.hold_next()
        config.set("test.value", "older")
        config.save_later()
        assert entered.wait(5)  # the worker's snapshot holds "older"
        config.set("test.value", "newer")
        saver = threading.Thread(target=config.save, daemon=True)
        saver.start()
        saver.join(0.2)
        assert saver.is_alive()  # waits for the write in progress
        release.set()
        saver.join(5)
        assert not saver.is_alive()
        assert config.flush_pending()
        assert _on_disk(config, "test.value") == "newer"
        assert "newer" in writes.calls[-1][2]

    def test_saves_on_several_threads_end_with_the_newest(
            self, config, writes):
        import threading
        entered, release = writes.hold_next()
        config.set("test.value", "first")
        threads = [threading.Thread(target=config.save, daemon=True)]
        threads[0].start()
        assert entered.wait(5)
        seq = config._snapshot_seq
        for step, value in enumerate(("older", "newer"), start=1):
            config.set("test.value", value)
            threads.append(threading.Thread(target=config.save, daemon=True))
            threads[-1].start()
            _wait_for(lambda step=step: config._snapshot_seq == seq + step)
        release.set()
        for thread in threads:
            thread.join(5)
            assert not thread.is_alive()
        assert _on_disk(config, "test.value") == "newer"
        assert "newer" in writes.calls[-1][2]
        assert 2 <= len(writes.calls) <= 3

    def test_an_older_snapshot_is_skipped_once_a_newer_one_is_published(
            self, config, writes):
        """Forced order: the older snapshot reaches the write lock only
        after the newer one was published. The test thread holds the write
        lock first (only it, while no thread holds or waits for ``_lock``)
        and saves newer data inside it; the lock is reentrant."""
        import threading
        seq = config._snapshot_seq
        config._save_lock.acquire()
        try:
            config.set("test.value", "older")
            older = threading.Thread(target=config.save, name="older",
                                     daemon=True)
            older.start()
            _wait_for(lambda: config._snapshot_seq == seq + 1)
            older.join(0.2)
            assert older.is_alive()  # its snapshot waits for the write lock
            config.set("test.value", "newer")
            config.save()
            assert config._published_seq == seq + 2
        finally:
            config._save_lock.release()
        older.join(5)
        assert not older.is_alive()
        # The older one wrote nothing; the file is the newer snapshot.
        assert [name for name, _at, _text in writes.calls] == [
            threading.current_thread().name]
        assert _on_disk(config, "test.value") == "newer"
        assert config._published_seq == seq + 2

    def test_a_snapshot_from_before_a_reload_is_skipped(
            self, config, writes):
        """Forced order: a snapshot taken before a reload reaches the write
        lock only after the reload. Held as in the test above."""
        import threading
        config.set("test.value", "on disk")
        config.save()
        seq = config._snapshot_seq
        config._save_lock.acquire()
        try:
            config.set("test.value", "before reload")
            stale = threading.Thread(target=config.save, name="stale",
                                     daemon=True)
            stale.start()
            _wait_for(lambda: config._snapshot_seq == seq + 1)
            stale.join(0.2)
            assert stale.is_alive()
            config.reload()
            assert config.get("test.value") == "on disk"
        finally:
            config._save_lock.release()
        stale.join(5)
        assert not stale.is_alive()
        assert [name for name, _at, _text in writes.calls] == [
            threading.current_thread().name]  # the setup's save only
        assert _on_disk(config, "test.value") == "on disk"

    def test_a_request_during_a_failing_write_is_written_by_a_later_try(
            self, config, writes, delay, caplog):
        delay(0.01)
        entered, release = writes.hold_next()
        writes.fail_next = 1  # the held write fails, later ones succeed
        config.set("test.first", "first-value")
        with caplog.at_level("ERROR", logger="memanga.config"):
            config.save_later()
            assert entered.wait(5)
            config.set("test.second", "second-value")
            config.save_later()  # during the write that will fail
            release.set()
            # No flush, no new request: it is tried again.
            _wait_for(lambda: not config.save_pending
                      and config._writer is None)
        assert config._failures == 1
        assert caplog.text.count("Could not save the settings") == 1
        assert writes.threads() == [self.WRITER, self.WRITER]
        assert _on_disk(config, "test.first") == "first-value"
        assert _on_disk(config, "test.second") == "second-value"

    # A save in flight whose snapshot covers every request: the worker,
    # coming due meanwhile, waits for it instead of writing again.

    @staticmethod
    def _held_save(config, writes):
        """A synchronous save on thread "saver" whose write is held;
        returns (thread, release, errors)."""
        import threading
        entered, release = writes.hold_next()
        errors = []

        def run():
            try:
                config.save()
            except Exception as error:
                errors.append(error)
        saver = threading.Thread(target=run, name="saver", daemon=True)
        saver.start()
        assert entered.wait(5)
        return saver, release, errors

    @staticmethod
    def _past_due(config):
        import time
        due = config._due
        assert due is not None
        _wait_for(lambda: time.monotonic() > due + 0.1)

    def test_a_save_in_progress_covers_a_request_coming_due(
            self, config, writes, delay):
        delay(0.3)
        config.set("test.value", "covered")
        config.save_later()
        saver, release, errors = self._held_save(config, writes)
        self._past_due(config)  # the worker came due during the write
        assert writes.threads() == ["saver"]
        release.set()
        saver.join(5)
        _wait_for(lambda: config._writer is None)
        assert errors == []
        assert writes.threads() == ["saver"]  # no second write
        assert not config.save_pending
        assert _on_disk(config, "test.value") == "covered"

    def test_a_request_during_a_covering_save_is_still_written(
            self, config, writes, delay):
        delay(0.3)
        config.set("test.first", "first-value")
        config.save_later()
        saver, release, errors = self._held_save(config, writes)
        self._past_due(config)
        config.set("test.second", "second-value")
        config.save_later()  # not covered by the save in flight
        release.set()
        saver.join(5)
        _wait_for(lambda: not config.save_pending
                  and config._writer is None)
        assert errors == []
        assert writes.threads() == ["saver", self.WRITER]
        assert "second-value" in writes.calls[1][2]
        assert _on_disk(config, "test.first") == "first-value"
        assert _on_disk(config, "test.second") == "second-value"

    def test_a_failed_covering_save_leaves_the_request_to_the_worker(
            self, config, writes, delay):
        delay(0.3)
        config.set("test.value", "kept")
        config.save_later()
        writes.fail_next = 1  # the held save's write fails
        saver, release, errors = self._held_save(config, writes)
        self._past_due(config)
        release.set()
        saver.join(5)
        # No flush, no new request: the waiting worker writes it once.
        _wait_for(lambda: not config.save_pending
                  and config._writer is None)
        assert [type(e) for e in errors] == [OSError]
        assert writes.threads() == ["saver", self.WRITER]
        assert config._failures == 0  # the failure was the saver's
        assert _on_disk(config, "test.value") == "kept"

    def test_reload_ends_a_worker_waiting_on_a_covering_save(
            self, config, writes, delay):
        import threading
        import time
        delay(0.3)
        config.set("test.value", "covered")
        config.save_later()
        saver, release, errors = self._held_save(config, writes)
        self._past_due(config)
        reloaded = []

        def reload():
            config.reload()  # waits for the write in progress
            reloaded.append(time.monotonic())
        reloader = threading.Thread(target=reload, daemon=True)
        reloader.start()
        reloader.join(0.2)
        assert reloader.is_alive()
        release.set()
        for thread in (saver, reloader):
            thread.join(5)
            assert not thread.is_alive()
        _wait_for(lambda: config._writer is None)
        assert errors == []
        assert writes.threads() == ["saver"]  # nothing after the reload
        assert all(at < reloaded[0] for _name, at, _text in writes.calls)
        assert not config.save_pending
        assert config.get("test.value") == "covered"

    def test_a_holder_of_the_lock_can_save_during_a_background_write(
            self, config, writes, delay):
        import threading
        delay(0.01)
        entered, release = writes.hold_next()
        config.set("test.value", "background")
        config.save_later()
        assert entered.wait(5)

        def change_and_save():
            # As the tracker importer does: the config lock held across
            # a change and its save.
            with config._lock:
                config.set("test.value", "held")
                config.save()
        holder = threading.Thread(target=change_and_save, daemon=True)
        holder.start()
        holder.join(0.2)
        assert holder.is_alive()
        release.set()
        holder.join(5)
        assert not holder.is_alive()
        assert config.flush_pending()
        assert _on_disk(config, "test.value") == "held"

    def test_the_worker_waits_for_a_holder_of_the_lock(
            self, config, writes, delay):
        import time
        delay(0.01)
        with config._lock:
            config.set("test.value", "requested")
            config.save_later()
            time.sleep(0.2)  # the worker is due and waits for the lock
            assert writes.calls == []
            config.set("test.value", "held")
            config.save()
        assert config.flush_pending()
        assert config._writer is None
        assert _on_disk(config, "test.value") == "held"

    def test_reset_during_a_background_write_does_not_deadlock(
            self, config, writes, delay):
        import threading
        delay(0.01)
        entered, release = writes.hold_next()
        config.set("gui.sort_by", "status")
        config.save_later()
        assert entered.wait(5)
        resetter = threading.Thread(target=config.reset, daemon=True)
        resetter.start()
        resetter.join(0.2)
        assert resetter.is_alive()
        release.set()
        resetter.join(5)
        assert not resetter.is_alive()
        assert config.flush_pending()
        assert _on_disk(config, "gui.sort_by") == "title"

    def test_a_failed_write_is_kept_and_never_retried_in_a_loop(
            self, config, writes, delay, caplog, monkeypatch):
        import threading
        import time
        delay(0.01)
        uncaught = []
        monkeypatch.setattr(threading, "excepthook", uncaught.append)
        writes.fail = True
        config.set("test.secret", "s3cret-value")
        with caplog.at_level("ERROR", logger="memanga.config"):
            config.save_later()
            _wait_for(lambda: config._failures == 1
                      and config._writer is None)
        assert config.save_pending
        assert "OSError" in caplog.text
        assert "s3cret-value" not in caplog.text
        assert "No space" not in caplog.text
        time.sleep(0.2)
        assert len(writes.calls) == 1  # no retry loop
        assert config.flush_pending() is False  # one more try, failed
        assert len(writes.calls) == 2
        assert config.save_pending and config._writer is None
        writes.fail = False
        config.save()
        assert not config.save_pending
        assert config.flush_pending() is True
        assert len(writes.calls) == 3
        assert uncaught == []
        assert _on_disk(config, "test.secret") == "s3cret-value"

    @pytest.mark.parametrize("asked_meanwhile", [False, True])
    def test_an_unforeseen_error_is_shown_and_does_not_stop_later_saves(
            self, config, delay, monkeypatch, asked_meanwhile):
        delay(0.01)
        shown, real = [], config.save
        monkeypatch.setattr(threading, "excepthook",
                            lambda args: shown.append(args.exc_type))

        def broken_once():
            monkeypatch.setattr(config, "save", real)
            if asked_meanwhile:
                config.set("test.second", "two")
                config.save_later()
            raise ZeroDivisionError

        monkeypatch.setattr(config, "save", broken_once)
        config.set("test.first", "one")
        config.save_later()
        _wait_for(lambda: shown and config._writer is None)
        assert shown == [ZeroDivisionError]
        assert config._failures == 1
        assert config.save_pending is not asked_meanwhile
        assert config.flush_pending() is True
        assert _on_disk(config, "test.first") == "one"

    def test_a_request_after_a_failure_tries_again(
            self, config, writes, delay):
        delay(0.01)
        writes.fail = True
        config.set("test.value", "one")
        config.save_later()
        _wait_for(lambda: config._failures == 1 and config._writer is None)
        writes.fail = False
        config.set("test.value", "two")
        config.save_later()
        _wait_for(lambda: not config.save_pending and config._writer is None)
        assert len(writes.calls) == 2
        assert _on_disk(config, "test.value") == "two"

    def test_flush_gives_up_after_its_timeout_and_can_be_repeated(
            self, config, writes, delay):
        import time
        delay(0.01)
        entered, release = writes.hold_next()
        config.set("test.value", "slow")
        config.save_later()
        assert entered.wait(5)
        start = time.monotonic()
        assert config.flush_pending(timeout=0.2) is False
        assert time.monotonic() - start < 2
        assert config.save_pending
        release.set()
        assert config.flush_pending() is True
        assert len(writes.calls) == 1
        assert _on_disk(config, "test.value") == "slow"

    def test_an_unloaded_config_never_writes(
            self, isolated_home, writes, delay):
        from memanga.config import Config, ConfigError
        delay(0.01)
        path = isolated_home / ".config" / "memanga" / "config.yaml"
        path.write_text("manga: [unclosed\n", encoding="utf-8")
        cfg = Config(tolerate_errors=True)
        cfg.set("test.value", "x")
        with pytest.raises(ConfigError):
            cfg.save_later()
        assert not cfg.save_pending and cfg._writer is None
        assert cfg.flush_pending() is True
        assert writes.calls == []
        assert path.read_text(encoding="utf-8") == "manga: [unclosed\n"

    def test_reload_drops_the_waiting_requests(self, config, writes, delay):
        delay(60)
        config.set("test.value", "unsaved")
        config.save_later()
        config.reload()
        assert not config.save_pending
        assert config.get("test.value") is None
        assert config.flush_pending() is True
        assert writes.calls == []

    def test_no_snapshot_from_before_a_reload_is_written_after_it(
            self, config, writes, delay, monkeypatch):
        import threading
        delay(0.01)
        entered, release = writes.hold_next()
        config.set("test.value", "background")
        config.save_later()
        assert entered.wait(5)
        seq = config._snapshot_seq
        config.set("test.value", "before reload")
        saver = threading.Thread(target=config.save, daemon=True)
        saver.start()
        _wait_for(lambda: config._snapshot_seq == seq + 1)
        # reload() reads the file while it holds the write lock, so no
        # write is in progress then: this counts the writes before it.
        written_before = []
        load = config._load

        def counting_load():
            written_before.append(len(writes.calls))
            return load()
        monkeypatch.setattr(config, "_load", counting_load)
        reloader = threading.Thread(target=config.reload, daemon=True)
        reloader.start()
        reloader.join(0.2)
        assert reloader.is_alive()  # waits for the write in progress
        release.set()
        for thread in (saver, reloader):
            thread.join(5)
            assert not thread.is_alive()
        # Whichever went first, the file is what the reload read, and
        # nothing was written after the reload.
        assert _on_disk(config, "test.value") == config.get("test.value")
        assert config.flush_pending()
        assert written_before == [len(writes.calls)]

    # A writer thread that can't be started leaves no writer behind: the
    # failure is counted and logged (its type only), the request stays
    # unsaved, and a later flush or request starts a writer again.

    @classmethod
    def _refuse_writer_start(cls, monkeypatch):
        """Thread.start raises for the settings writer only. Returns a
        function that puts the real start back."""
        import threading
        real_start = threading.Thread.start

        def start(thread):
            if thread.name == cls.WRITER:
                raise RuntimeError("can't start new thread")
            return real_start(thread)
        monkeypatch.setattr(threading.Thread, "start", start)
        return lambda: monkeypatch.setattr(threading.Thread, "start",
                                           real_start)

    def test_a_writer_that_cannot_start_is_retried_by_a_flush(
            self, config, writes, delay, monkeypatch, caplog):
        delay(0.01)
        restore = self._refuse_writer_start(monkeypatch)
        config.set("test.value", "sentinel-config-value")
        with caplog.at_level("ERROR", logger="memanga.config"):
            config.save_later()  # does not raise
            assert config._writer is None
            assert config._failures == 1
            assert config.save_pending
            # Still can't start: refused at once, not after the bound.
            assert config.flush_pending() is False
            assert config._writer is None
            assert config._failures == 2
            assert config.save_pending
        messages = [r.getMessage() for r in caplog.records
                    if r.name == "memanga.config"]
        assert len(messages) == 2
        for message in messages:
            assert "Could not start saving the settings" in message
            assert "RuntimeError" in message
            assert "sentinel-config-value" not in message
        assert writes.calls == []

        restore()
        assert config.flush_pending() is True
        assert not config.save_pending and config._writer is None
        assert writes.threads() == [self.WRITER]
        assert _on_disk(config, "test.value") == "sentinel-config-value"

    def test_a_later_request_starts_the_writer_again(
            self, config, writes, delay, monkeypatch, caplog):
        delay(0.01)
        restore = self._refuse_writer_start(monkeypatch)
        config.set("test.first", "one")
        with caplog.at_level("ERROR", logger="memanga.config"):
            config.save_later()
        assert config._writer is None
        assert config._failures == 1
        assert config.save_pending
        assert writes.calls == []

        restore()
        config.set("test.second", "two")
        config.save_later()
        _wait_for(lambda: not config.save_pending
                  and config._writer is None)
        assert writes.threads() == [self.WRITER]
        assert _on_disk(config, "test.first") == "one"
        assert _on_disk(config, "test.second") == "two"
        assert config.flush_pending() is True


class TestPartialChapterConfig:
    """Partial-chapter tolerance settings (issue #86)."""

    def test_disabled_by_default(self, config):
        assert config.partial_enabled is False
        # Default threshold is exposed as a float for the downloader.
        assert config.partial_threshold == 5.0

    def test_enable_and_set_threshold(self, config):
        config.set("partial_chapters.enabled", True)
        config.set("partial_chapters.threshold_percent", 10)
        assert config.partial_enabled is True
        assert config.partial_threshold == 10.0

    def test_threshold_falls_back_on_garbage(self, config):
        config.set("partial_chapters.threshold_percent", "not-a-number")
        assert config.partial_threshold == 5.0

    def test_threshold_clamps_above_100(self, config):
        config.set("partial_chapters.threshold_percent", 150)
        assert config.partial_threshold == 100.0

    def test_threshold_clamps_below_0(self, config):
        config.set("partial_chapters.threshold_percent", -20)
        assert config.partial_threshold == 0.0


class TestConfigPersistence:
    def test_save_then_reload(self, isolated_home):
        from memanga.config import Config
        c1 = Config()
        c1.set("delivery.naming_template", "{title}-{chapter}")
        c1.save()
        c2 = Config()  # fresh load from disk
        assert c2.get("delivery.naming_template") == "{title}-{chapter}"


class TestMangaList:
    def test_add_manga_via_set(self, config):
        config.set("manga", [{"title": "X", "url": "u"}])
        assert len(config.get("manga", [])) == 1

    def test_update_manga_mutates_and_persists(self, config):
        config.set("manga", [{"title": "X", "url": "u", "status": "reading"}])

        def _mutator(entry):
            entry["status"] = "completed"
            return True

        ok = config.update_manga("X", _mutator)
        assert ok
        assert config.get("manga")[0]["status"] == "completed"

    def test_update_manga_unknown_returns_false(self, config):
        config.set("manga", [])
        assert not config.update_manga("never", lambda e: True)


class TestKeyringHelpers:
    def test_set_then_get_app_password(self, config, monkeypatch):
        # Patch keyring so the test never touches the real OS keychain.
        store = {}
        import keyring
        monkeypatch.setattr(keyring, "set_password",
                            lambda s, u, p: store.__setitem__((s, u), p))
        monkeypatch.setattr(keyring, "get_password",
                            lambda s, u: store.get((s, u)))
        from memanga.config import set_app_password, get_app_password
        set_app_password(config, "secret-pw")
        assert get_app_password(config) == "secret-pw"

    def test_get_app_password_missing_returns_empty(self, config, monkeypatch):
        import keyring
        monkeypatch.setattr(keyring, "get_password", lambda s, u: None)
        from memanga.config import get_app_password
        # Contract: when nothing stored in keyring AND nothing in config,
        # return the empty string (not None — Config never stores None).
        assert get_app_password(config) == ""

    def test_the_test_keyring_is_in_memory(self, config, memory_keyring):
        from memanga.config import get_app_password, set_app_password, stored_app_password
        assert stored_app_password(config) == ("", False)
        assert set_app_password(config, "secret-pw") == "keyring"
        assert memory_keyring.values == {("memanga", "app_password"): "secret-pw"}
        assert get_app_password(config) == "secret-pw"


class TestUnansweredKeyring:
    """A keyring that does not answer (a locked collection whose prompt
    nobody answers): reads and saves end within the wait."""

    WAIT_S = 0.5

    @pytest.fixture
    def silent_keyring(self, monkeypatch):
        import keyring
        from memanga import keyring_access
        found = SimpleNamespace(release=threading.Event(), deleted=threading.Event(),
                                calls=[])
        keyring_access.call(lambda: None, wait=30)  # the keyring thread is up and idle

        def wait_for_release(*args):
            found.calls.append(args)
            found.release.wait()

        monkeypatch.setattr(keyring, "get_password", wait_for_release)
        monkeypatch.setattr(keyring, "set_password", wait_for_release)
        monkeypatch.setattr(keyring, "delete_password", lambda *args: found.deleted.set())
        keyring_access.set_default_wait(self.WAIT_S)
        yield found
        found.release.set()

    def test_a_read_uses_the_config_file(self, config, silent_keyring):
        from memanga.config import get_app_password, stored_app_password
        config.set("email.app_password", "config-pw")
        started = time.monotonic()
        assert stored_app_password(config) == ("config-pw", False)
        assert get_app_password(config) == "config-pw"
        assert time.monotonic() - started < 5
        assert silent_keyring.calls == []  # it is the newer copy, so no prompt either

    def test_a_read_with_nothing_else_is_unread(self, config, silent_keyring):
        from memanga.config import get_app_password, stored_app_password
        assert stored_app_password(config) == ("", True)
        assert stored_app_password(config, prompt=False) == ("", True)
        assert get_app_password(config) == ""

    def test_a_save_goes_to_the_config_file_and_a_late_write_is_taken_back(
            self, config, silent_keyring):
        from memanga.config import set_app_password, stored_app_password
        assert set_app_password(config, "secret-pw") == "config"
        config.reload()
        assert config.get("email.app_password") == "secret-pw"
        assert stored_app_password(config) == ("secret-pw", False)
        silent_keyring.release.set()
        assert silent_keyring.deleted.wait(5)

    def test_store_in_keyring_does_not_wait_forever(self, config, silent_keyring):
        from memanga.config import store_in_keyring
        started = time.monotonic()
        assert store_in_keyring("secret-pw") == "locked"
        assert time.monotonic() - started < 5
        assert config.get("email.app_password") == ""  # no config is touched
        silent_keyring.release.set()
        assert silent_keyring.deleted.wait(5)  # the late write is taken back

    def test_delivery_says_the_keyring_did_not_answer(self, config, silent_keyring):
        from memanga.config import (APP_PASSWORD_UNREAD, AppPasswordError,
                                    AppPasswordUnread, delivery_app_password)
        with pytest.raises(AppPasswordUnread) as raised:
            delivery_app_password(config)
        assert str(raised.value) == APP_PASSWORD_UNREAD
        assert isinstance(raised.value, AppPasswordError)

    def test_delivery_uses_the_config_file(self, config, silent_keyring):
        from memanga.config import delivery_app_password
        config.set("email.app_password", "config-pw")
        assert delivery_app_password(config) == "config-pw"


class TestDeliveryAppPassword:
    """The password a chapter is sent with, read when it is sent: a saved
    one the keyring does not give is an error, not "not configured"."""

    @pytest.fixture
    def failing_keyring(self, monkeypatch):
        """``keyring.get_password`` raises what ``failing_keyring.error``
        holds."""
        import keyring
        found = SimpleNamespace(error=None)

        def get_password(*args):
            raise found.error
        monkeypatch.setattr(keyring, "get_password", get_password)
        return found

    def test_a_password_in_the_keyring_is_sent(self, config, memory_keyring):
        from memanga.config import delivery_app_password
        memory_keyring.values[("memanga", "app_password")] = "keyring-pw"
        assert delivery_app_password(config) == "keyring-pw"

    def test_nothing_saved_anywhere_is_empty(self, config, memory_keyring):
        from memanga.config import delivery_app_password
        assert delivery_app_password(config) == ""

    def test_the_environment_wins_without_a_keyring_read(self, config, monkeypatch):
        from memanga import keyring_access
        from memanga.config import delivery_app_password

        def no_read(*args, **kwargs):
            pytest.fail("the keyring was read")
        monkeypatch.setattr(keyring_access, "get_password", no_read)
        monkeypatch.setenv("MEMANGA_SMTP_PASSWORD", "env-pw")
        assert delivery_app_password(config) == "env-pw"

    def test_an_unusable_override_gives_none_without_raising(self, config, tmp_path,
                                                            monkeypatch):
        from memanga.config import delivery_app_password
        config.set("email.app_password", "config-pw")
        monkeypatch.setenv("MEMANGA_SMTP_PASSWORD_FILE", str(tmp_path / "missing"))
        assert delivery_app_password(config) == ""

    def test_a_locked_keyring_is_unread(self, config, failing_keyring):
        from keyring.errors import KeyringLocked
        from memanga.config import (APP_PASSWORD_UNREAD, AppPasswordUnread,
                                    delivery_app_password, stored_app_password)
        failing_keyring.error = KeyringLocked("Failed to unlock the collection!")
        assert stored_app_password(config) == ("", True)
        with pytest.raises(AppPasswordUnread) as raised:
            delivery_app_password(config)
        assert str(raised.value) == APP_PASSWORD_UNREAD
        # A password in the config file is used all the same.
        config.set("email.app_password", "config-pw")
        assert stored_app_password(config) == ("config-pw", False)
        assert delivery_app_password(config) == "config-pw"

    def test_another_keyring_error_counts_as_none(self, config, failing_keyring):
        from memanga.config import delivery_app_password, stored_app_password
        failing_keyring.error = RuntimeError("no backend")
        assert stored_app_password(config) == ("", False)
        assert delivery_app_password(config) == ""

    def test_the_unread_text_is_not_masked_in_logs(self):
        from memanga.config import APP_PASSWORD_UNREAD
        from memanga.output import redact
        assert redact(APP_PASSWORD_UNREAD) == APP_PASSWORD_UNREAD


class TestAppPasswordStorage:
    """Issue #247: the plaintext fallback is reported, and the password
    can be injected through the environment."""

    @pytest.fixture
    def keyring_store(self, monkeypatch):
        import keyring
        store = {}
        monkeypatch.setattr(keyring, "set_password",
                            lambda s, u, p: store.__setitem__((s, u), p))
        monkeypatch.setattr(keyring, "get_password",
                            lambda s, u: store.get((s, u)))
        return store

    @pytest.fixture
    def broken_keyring(self, monkeypatch):
        import keyring

        def broken(*a):
            raise RuntimeError("no backend")
        monkeypatch.setattr(keyring, "set_password", broken)
        monkeypatch.setattr(keyring, "get_password", broken)

    def test_keyring_store_reported_and_config_cleared(self, config, keyring_store):
        from memanga.config import set_app_password
        config.set("email.app_password", "old-plain")
        assert set_app_password(config, "secret-pw") == "keyring"
        assert config.get("email.app_password") == ""
        assert keyring_store == {("memanga", "app_password"): "secret-pw"}

    def test_store_in_keyring_says_kept(self, keyring_store):
        from memanga.config import store_in_keyring
        assert store_in_keyring("secret-pw") == "kept"
        assert keyring_store == {("memanga", "app_password"): "secret-pw"}

    @pytest.fixture
    def no_keyring(self, monkeypatch):
        import keyring
        from keyring.errors import NoKeyringError

        def missing(*args):
            raise NoKeyringError("No recommended backend was available.")
        monkeypatch.setattr(keyring, "set_password", missing)
        monkeypatch.setattr(keyring, "get_password", missing)

    @pytest.fixture
    def discarding_keyring(self, monkeypatch):
        import keyring
        monkeypatch.setattr(keyring, "set_password", lambda s, u, p: None)
        monkeypatch.setattr(keyring, "get_password", lambda s, u: None)

    def test_store_in_keyring_says_unusable(self, no_keyring):
        from memanga.config import store_in_keyring
        assert store_in_keyring("secret-pw") == "unusable"

    def test_store_in_keyring_says_failed(self, broken_keyring):
        from memanga.config import store_in_keyring
        assert store_in_keyring("secret-pw") == "failed"

    def test_a_discarding_keyring_is_unusable(self, monkeypatch):
        import keyring
        from memanga.config import store_in_keyring
        monkeypatch.setattr(keyring, "set_password", lambda s, u, p: None)
        monkeypatch.setattr(keyring, "get_password", lambda s, u: None)
        assert store_in_keyring("secret-pw") == "unusable"

    def test_store_in_keyring_says_locked(self, monkeypatch):
        import keyring
        from keyring.errors import KeyringLocked
        from memanga.config import store_in_keyring

        def locked(*args):
            raise KeyringLocked("Failed to unlock the collection!")
        monkeypatch.setattr(keyring, "set_password", locked)
        assert store_in_keyring("secret-pw") == "locked"

    def test_record_clears_the_plain_copy_when_kept(self, config, monkeypatch):
        from memanga.config import record_app_password
        config.set("email.app_password", "old-plain")
        config.save()
        assert record_app_password(config, "secret-pw", True) == "keyring"
        config.reload()
        assert config.get("email.app_password") == ""
        # Without a plain copy the config file is not written.
        saves = []
        monkeypatch.setattr(config, "save", lambda *a, **k: saves.append(1))
        assert record_app_password(config, "secret-pw", True) == "keyring"
        assert saves == []

    def test_record_writes_the_config_when_not_kept(self, config):
        from memanga.config import record_app_password
        assert record_app_password(config, "secret-pw", False) == "config"
        config.reload()
        assert config.get("email.app_password") == "secret-pw"

    @pytest.mark.parametrize("kept", [True, False])
    def test_record_raises_what_the_save_raises(self, config, monkeypatch, kept):
        from memanga.config import record_app_password
        config.set("email.app_password", "old-plain")

        def fail(*args, **kwargs):
            raise OSError("disk full")
        monkeypatch.setattr(config, "save", fail)
        with pytest.raises(OSError):
            record_app_password(config, "secret-pw", kept)

    def test_keyring_failure_falls_back_to_config(self, config, broken_keyring):
        from memanga.config import get_app_password, set_app_password
        assert set_app_password(config, "secret-pw") == "config"
        config.reload()
        assert config.get("email.app_password") == "secret-pw"
        assert get_app_password(config) == "secret-pw"

    @pytest.fixture
    def locked_keyring(self, keyring_store, monkeypatch):
        """A keyring with an older password in it, locked until ``unlock()``."""
        import keyring
        from keyring.errors import KeyringLocked
        opened = keyring.get_password, keyring.set_password
        keyring_store[("memanga", "app_password")] = "old-pw"

        def locked(*args):
            raise KeyringLocked("Failed to unlock the collection!")

        def unlock():
            monkeypatch.setattr(keyring, "get_password", opened[0])
            monkeypatch.setattr(keyring, "set_password", opened[1])
        monkeypatch.setattr(keyring, "get_password", locked)
        monkeypatch.setattr(keyring, "set_password", locked)
        return SimpleNamespace(unlock=unlock, values=keyring_store)

    def test_a_newer_password_wins_once_the_keyring_opens(self, config, locked_keyring):
        from memanga.config import delivery_app_password, set_app_password
        assert set_app_password(config, "new-pw") == "config"
        assert delivery_app_password(config) == "new-pw"
        locked_keyring.unlock()
        assert delivery_app_password(config) == "new-pw"

    def test_the_next_save_replaces_the_old_keyring_entry(self, config, locked_keyring):
        from memanga.config import get_app_password, set_app_password
        set_app_password(config, "new-pw")
        locked_keyring.unlock()
        assert set_app_password(config, "newest-pw") == "keyring"
        assert get_app_password(config) == "newest-pw"
        assert list(locked_keyring.values.values()) == ["newest-pw"]

    @pytest.mark.parametrize("blank", ["", "  ", None])
    def test_a_blank_config_value_is_no_password(self, config, keyring_store, blank):
        from memanga.config import get_app_password
        keyring_store[("memanga", "app_password")] = "keyring-pw"
        config.set("email.app_password", blank)
        assert get_app_password(config) == "keyring-pw"

    def test_a_password_in_a_locked_keyring_is_not_called_removed(self, config, locked_keyring):
        from memanga.config import AppPasswordUnread, set_app_password
        config.set("email.app_password", "plain-pw")
        with pytest.raises(AppPasswordUnread, match="was not removed"):
            set_app_password(config, "")
        assert config.get("email.app_password") == "plain-pw"

    @pytest.mark.parametrize("keyring_here", ["no_keyring", "discarding_keyring", "keyring_store"])
    def test_a_password_is_removed(self, config, request, keyring_here):
        from memanga.config import get_app_password, set_app_password
        request.getfixturevalue(keyring_here)
        config.set("email.app_password", "plain-pw")
        assert set_app_password(config, "") == "removed"
        config.reload()
        assert get_app_password(config) == ""

    def test_a_failing_keyring_keeps_the_newer_password(self, config, keyring_store,
                                                        monkeypatch):
        import keyring
        from keyring.errors import InitError
        from memanga.config import AppPasswordUnread, get_app_password, set_app_password
        keyring_store[("memanga", "app_password")] = "old-pw"

        def failing(*args):
            raise InitError("Failed to connect to the service")
        with monkeypatch.context() as service_down:
            service_down.setattr(keyring, "get_password", failing)
            service_down.setattr(keyring, "set_password", failing)
            assert set_app_password(config, "new-pw") == "config"
            with pytest.raises(AppPasswordUnread, match="was not removed"):
                set_app_password(config, "")
        config.reload()
        assert get_app_password(config) == "new-pw"

    def test_a_settings_reset_keeps_the_newer_password(self, config, locked_keyring):
        from memanga.config import get_app_password, set_app_password
        from memanga.gui.quick.core import settings_fields
        set_app_password(config, "new-pw")
        locked_keyring.unlock()
        settings_fields.reset(config)
        config.reload()
        assert get_app_password(config) == "new-pw"

    def test_discarding_keyring_counts_as_unavailable(self, config, monkeypatch):
        import keyring
        monkeypatch.setattr(keyring, "set_password", lambda s, u, p: None)
        monkeypatch.setattr(keyring, "get_password", lambda s, u: None)
        from memanga.config import get_app_password, set_app_password
        assert set_app_password(config, "secret-pw") == "config"
        assert get_app_password(config) == "secret-pw"

    def test_plaintext_notice_names_path_not_password(self, config, broken_keyring):
        from memanga.config import plaintext_password_notice, set_app_password
        set_app_password(config, "secret-pw")
        notice = plaintext_password_notice(config)
        assert str(config.config_path) in notice
        assert "MEMANGA_SMTP_PASSWORD_FILE" in notice
        assert "secret-pw" not in notice

    @pytest.mark.skipif(sys.platform == "win32", reason="POSIX permission bits")
    def test_plaintext_fallback_file_is_private(self, config, broken_keyring):
        import os
        import stat
        from memanga.config import set_app_password
        set_app_password(config, "secret-pw")
        mode = stat.S_IMODE(os.stat(config.config_path).st_mode)
        assert mode & 0o077 == 0

    def test_env_password_wins_and_is_not_stored(self, config, keyring_store,
                                                 monkeypatch):
        from memanga.config import get_app_password
        keyring_store[("memanga", "app_password")] = "keyring-pw"
        config.set("email.app_password", "config-pw")
        monkeypatch.setenv("MEMANGA_SMTP_PASSWORD", "env-pw")
        assert get_app_password(config) == "env-pw"
        assert config.get("email.app_password") == "config-pw"
        assert keyring_store == {("memanga", "app_password"): "keyring-pw"}
        assert not config.config_path.exists()

    def test_password_file_wins_and_strips_newline(self, config, keyring_store,
                                                   monkeypatch, tmp_path):
        from memanga.config import get_app_password
        keyring_store[("memanga", "app_password")] = "keyring-pw"
        secret = tmp_path / "smtp_password"
        secret.write_bytes(b"file pw with spaces\n")
        monkeypatch.setenv("MEMANGA_SMTP_PASSWORD_FILE", str(secret))
        assert get_app_password(config) == "file pw with spaces"

    def test_empty_env_values_count_as_unset(self, config, keyring_store,
                                             monkeypatch):
        from memanga.config import app_password_override, get_app_password
        keyring_store[("memanga", "app_password")] = "keyring-pw"
        monkeypatch.setenv("MEMANGA_SMTP_PASSWORD", "")
        monkeypatch.setenv("MEMANGA_SMTP_PASSWORD_FILE", "")
        assert app_password_override() is None
        assert get_app_password(config) == "keyring-pw"

    @pytest.mark.parametrize("problem", ["both", "missing", "empty", "directory",
                                         "too_large", "not_utf8"])
    def test_unusable_override_fails_safe(self, config, keyring_store, monkeypatch,
                                          tmp_path, caplog, problem):
        from memanga.config import (AppPasswordError, app_password_override,
                                    get_app_password)
        keyring_store[("memanga", "app_password")] = "keyring-pw"
        config.set("email.app_password", "config-pw")
        secret = tmp_path / "smtp_password"
        if problem == "both":
            secret.write_text("file-pw", encoding="utf-8")
            monkeypatch.setenv("MEMANGA_SMTP_PASSWORD", "env-pw")
        elif problem == "empty":
            secret.write_text("\n", encoding="utf-8")
        elif problem == "directory":
            secret.mkdir()
        elif problem == "too_large":
            secret.write_text("x" * 5000, encoding="utf-8")
        elif problem == "not_utf8":
            secret.write_bytes(b"\xff\xfe\xfa")
        monkeypatch.setenv("MEMANGA_SMTP_PASSWORD_FILE", str(secret))

        with pytest.raises(AppPasswordError) as excinfo:
            app_password_override()
        message = str(excinfo.value)
        assert "file-pw" not in message and "env-pw" not in message
        # Never falls back to a stored password, and never raises.
        with caplog.at_level("WARNING", logger="memanga.config"):
            assert get_app_password(config) == ""
        assert "MEMANGA_SMTP_PASSWORD" in caplog.text
        assert "file-pw" not in caplog.text and "env-pw" not in caplog.text

    @pytest.mark.parametrize("file_name, reason", [
        # open() raises ValueError
        ("smtp\x00password", "not a valid file path"),
        # POSIX: the user lookup in expanduser() raises ValueError. Windows
        # resolves no other user's "~name" at all (RuntimeError).
        ("~memanga-no-such-user-247\x00/pw",
         "cannot resolve the home folder" if sys.platform == "win32"
         else "not a valid file path"),
    ])
    def test_nul_in_password_file_path_fails_safe(self, config, keyring_store,
                                                  monkeypatch, caplog, file_name,
                                                  reason):
        # A NUL must not escape get_app_password, wherever it is caught.
        # The OS environment cannot hold a NUL, so the value is injected
        # through a mapping, and config's os.environ is replaced by a
        # plain dict for this test only.
        from memanga import config as config_mod
        keyring_store[("memanga", "app_password")] = "keyring-pw"
        config.set("email.app_password", "config-pw")
        environ = {"MEMANGA_SMTP_PASSWORD_FILE": file_name}
        with pytest.raises(config_mod.AppPasswordError) as excinfo:
            config_mod.app_password_override(environ)
        message = str(excinfo.value)
        assert "MEMANGA_SMTP_PASSWORD_FILE" in message
        assert reason in message
        monkeypatch.setattr(config_mod.os, "environ",
                            dict(config_mod.os.environ, **environ))
        with caplog.at_level("WARNING", logger="memanga.config"):
            assert config_mod.get_app_password(config) == ""
        for text in (message, caplog.text):
            assert "keyring-pw" not in text and "config-pw" not in text

    def test_unknown_user_in_password_file_path_fails_safe(self, config, keyring_store,
                                                           monkeypatch):
        # Through the real environment: get_app_password never raises.
        from memanga.config import (AppPasswordError, app_password_override,
                                    get_app_password)
        keyring_store[("memanga", "app_password")] = "keyring-pw"
        monkeypatch.setenv("MEMANGA_SMTP_PASSWORD_FILE",
                           "~memanga-no-such-user-247/smtp_password")
        with pytest.raises(AppPasswordError) as excinfo:
            app_password_override()
        assert "MEMANGA_SMTP_PASSWORD_FILE" in str(excinfo.value)
        assert get_app_password(config) == ""

    def test_unresolvable_home_in_password_file_path(self, monkeypatch):
        from memanga import config as config_mod

        def no_home(self):
            raise RuntimeError("Could not determine home directory.")
        monkeypatch.setattr(config_mod.Path, "expanduser", no_home)
        with pytest.raises(config_mod.AppPasswordError) as excinfo:
            config_mod.app_password_override(
                {"MEMANGA_SMTP_PASSWORD_FILE": "~/smtp_password"})
        assert "home folder" in str(excinfo.value)


class TestInvalidConfigFile:
    def _write(self, isolated_home, text):
        path = isolated_home / ".config" / "memanga" / "config.yaml"
        path.write_text(text, encoding="utf-8")
        return path

    def test_strict_by_default(self, isolated_home):
        import yaml
        from memanga.config import Config
        self._write(isolated_home, "manga: [unclosed\n")
        with pytest.raises(yaml.YAMLError):
            Config()

    @pytest.mark.parametrize("text", ["manga: [unclosed\n", "- just\n- a list\n"])
    def test_tolerant_loads_defaults_and_refuses_save(self, isolated_home, text):
        from memanga.config import Config, ConfigError
        path = self._write(isolated_home, text)
        cfg = Config(tolerate_errors=True)
        assert cfg.load_error
        assert cfg.get("manga") == []
        with pytest.raises(ConfigError):
            cfg.save()
        assert path.read_text(encoding="utf-8") == text

    def test_reload_clears_error_once_fixed(self, isolated_home):
        from memanga.config import Config
        path = self._write(isolated_home, "manga: [unclosed\n")
        cfg = Config(tolerate_errors=True)
        path.write_text("manga: []\n", encoding="utf-8")
        cfg.reload()
        assert cfg.load_error is None
        cfg.save()


class TestConfigKeys:
    """Schema behind `config get/set/edit` (issue #353)."""

    @pytest.mark.parametrize("key,text,expected", [
        ("delivery.output_format", "EPUB", "epub"),
        ("delivery.mode", "email", "email"),
        ("delivery.delete_after_send", "yes", True),
        ("gui.auto_check", "off", False),
        ("email.smtp_port", "587", 587),
        ("email.smtp_tls", "Implicit", "implicit"),
        ("email.smtp_tls", "starttls", "starttls"),
        ("email.smtp_tls", "auto", "auto"),
        ("email.smtp_timeout", "30", 30),
        ("email.max_email_mb", "20", 20),
        ("partial_chapters.threshold_percent", "12.5", 12.5),
        ("cron.time", "6:5", "06:05"),
        ("delivery.post_processing.command", "", ""),
        ("email.kindle_email", "me@kindle.com", "me@kindle.com"),
        ("trackers.auto_sync", "off", False),
        ("trackers.anilist.client_id", " 12345 ", "12345"),
        ("trackers.anilist.client_id", "", ""),
        ("trackers.mal.client_id", "0123abcdef", "0123abcdef"),
        ("trackers.mal.redirect_uri", "http://127.0.0.1:8080/cb",
         "http://127.0.0.1:8080/cb"),
        ("trackers.mal.redirect_uri", "", ""),
    ])
    def test_parse_accepts(self, key, text, expected):
        from memanga.config import parse_config_value
        value = parse_config_value(key, text)
        assert value == expected
        assert type(value) is type(expected)

    @pytest.mark.parametrize("key,text", [
        ("delivery.output_format", "mobi"),
        ("delivery.delete_after_send", "maybe"),
        ("email.smtp_port", "0"),
        ("email.smtp_port", "70000"),
        ("email.smtp_port", "5.5"),
        # Issue #366: no cleartext mode, and no guessing at other names.
        ("email.smtp_tls", "none"),
        ("email.smtp_tls", "ssl"),
        ("email.smtp_tls", ""),
        ("email.smtp_timeout", "0"),
        ("email.smtp_timeout", "601"),
        ("email.max_email_mb", "9"),
        ("email.max_email_mb", "51"),
        ("email.max_email_mb", "20.5"),
        ("partial_chapters.threshold_percent", "150"),
        ("partial_chapters.threshold_percent", "nan"),
        ("cron.time", "25:00"),
        ("cron.time", "noon"),
        ("delivery.naming_template", "  "),
        ("gui.auto_check_interval", "5"),
        ("mangadex.removed_group_ids", "x"),
        ("trackers.auto_sync", "sometimes"),
        ("trackers.anilist.client_id", "AbCdEfSecretValue0123"),
        ("trackers.mal.client_id", "two words"),
        ("trackers.mal.redirect_uri", "https://example.test/callback"),
        ("trackers.mal.redirect_uri", "http://localhost/callback"),
    ])
    def test_parse_rejects(self, key, text):
        from memanga.config import parse_config_value
        with pytest.raises(ValueError):
            parse_config_value(key, text)

    def test_unknown_key(self):
        from memanga.config import UnknownConfigKey, parse_config_value
        with pytest.raises(UnknownConfigKey):
            parse_config_value("manga", "[]")

    def test_defaults_are_valid(self, isolated_home):
        from memanga.config import CONFIG_KEYS, Config, config_value_problem
        cfg = Config()
        # Issue #345: no default on purpose; unset keeps "all" for configs
        # that already used email delivery. The title bar: unset is the
        # system's own default, true and false are the user's choice.
        # The layouts and online reading: unset until the desktop app or
        # `config set` writes them.
        unset = {"email.kindle_scope", "gui.native_title_bar",
                 "gui.view_mode", "gui.reader_view_mode", "reader.read_online"}
        for key in CONFIG_KEYS:
            if key in unset:
                assert cfg.get(key) is None, key
                continue
            assert config_value_problem(key, cfg.get(key)) is None, key

    @pytest.mark.parametrize("key,value", [
        ("email.smtp_port", "587"),
        ("email.smtp_port", True),
        ("email.smtp_tls", "tls"),
        ("email.smtp_tls", 465),
        ("delivery.delete_after_send", "yes"),
        ("delivery.output_format", "mobi"),
        ("cron.time", 450),  # unquoted 7:30 in YAML 1.1
        ("partial_chapters.threshold_percent", 101),
        ("mangadex.removed_group_ids", "abc"),
        ("mangadex.removed_group_ids", ["Group Name"]),
        ("mangadex.removed_group_ids", ["0e1f2a3b-4c5d-4e6f-8a9b-0c1d2e3f4a5b", 5]),
        # Issue #337
        ("gui.network_check", "off"),
        ("gui.mangadex_cover_fallback", 0),
        ("gui.network_check_hosts", "1.1.1.1:53"),
        ("gui.network_check_hosts", ["https://example.test"]),
        ("gui.network_check_hosts", ["example.test"]),
        ("gui.network_check_hosts", ["example.test:0"]),
        ("gui.network_check_hosts", ["2001:db8::1:443"]),
        ("gui.network_check_hosts", [443]),
        # Issue #405
        ("gui.search_chapter_counts", "no"),
        ("trackers.auto_sync", "yes"),
        ("trackers.anilist.client_id", "not-an-id"),
        ("trackers.anilist.client_id", 12345),
        ("trackers.mal.redirect_uri", "http://example.test:8080/cb"),
    ])
    def test_value_problem(self, key, value):
        from memanga.config import config_value_problem
        assert config_value_problem(key, value)

    @pytest.mark.parametrize("value", [
        [], ["1.1.1.1:53"], ["example.test:443", "[2001:db8::1]:443"],
    ])
    def test_network_check_hosts_accepted(self, value):
        from memanga.config import config_value_problem
        assert config_value_problem("gui.network_check_hosts", value) is None

    def test_every_wrong_blocked_group_is_named(self):
        from memanga.config import config_value_problem
        groups = ["Group Name", "0e1f2a3b-4c5d-4e6f-8a9b-0c1d2e3f4a5b", 5]
        problem = config_value_problem("mangadex.removed_group_ids", groups)
        assert problem == "expected group IDs, not 'Group Name', '5'"

    def test_blocked_groups_accepted(self):
        from memanga.config import config_value_problem
        groups = ["0e1f2a3b-4c5d-4e6f-8a9b-0c1d2e3f4a5b", " 1E1F2A3B-4C5D-4E6F-8A9B-0C1D2E3F4A5B "]
        assert config_value_problem("mangadex.removed_group_ids", groups) is None

    @pytest.mark.parametrize("key,text,expected", [
        ("gui.network_check", "false", False),
        ("gui.mangadex_cover_fallback", "off", False),
        ("gui.search_chapter_counts", "off", False),
    ])
    def test_network_privacy_switches_parse(self, key, text, expected):
        from memanga.config import parse_config_value
        assert parse_config_value(key, text) is expected

    def test_network_privacy_defaults(self, isolated_home):
        from memanga.config import Config
        cfg = Config()
        assert cfg.get("gui.network_check") is True
        assert cfg.get("gui.network_check_hosts") == []
        assert cfg.get("gui.mangadex_cover_fallback") is True
        assert cfg.get("gui.search_chapter_counts") is True

    @pytest.mark.parametrize("data,expected", [
        ({}, []),
        ({"delivery": {"mode": "local"}}, []),
        ({"delivery": {"post_processing": "oops"}},
         ["delivery.post_processing: expected a section"]),
        ({"delivery": None}, ["delivery: expected a section"]),
        ({"email": [], "gui": 3},
         ["email: expected a section", "gui: expected a section"]),
        ({"manga": "not checked here"}, []),
    ])
    def test_section_problems(self, data, expected):
        from memanga.config import config_section_problems
        assert config_section_problems(data) == expected


class TestValidationAtLoad:
    """Issue #293: known keys are checked when the file is loaded."""

    @staticmethod
    def _load(config, text, **kwargs):
        from memanga.config import Config
        config.config_path.write_text(text, encoding="utf-8")
        return Config(config.config_dir, **kwargs)

    @pytest.mark.parametrize("text,problem", [
        ("email: oops\n", "email: expected a section"),
        ("gui: []\n", "gui: expected a section"),
        ("delivery:\n  post_processing: 5\n",
         "delivery.post_processing: expected a section"),
    ])
    def test_broken_section_is_refused_and_kept(self, config, text, problem):
        from memanga.config import ConfigError
        with pytest.raises(ConfigError, match=problem):
            self._load(config, text)
        loaded = self._load(config, text, tolerate_errors=True)
        assert problem in loaded.load_error
        with pytest.raises(ConfigError):
            loaded.save()
        assert config.config_path.read_text(encoding="utf-8") == text

    def test_empty_section_takes_its_defaults(self, config):
        loaded = self._load(config, "delivery:\nemail:\n")
        assert loaded.load_error is None
        assert loaded.get("delivery.output_format") == "pdf"
        assert loaded.get("email.smtp_port") == 587
        assert loaded.validation_problems == []

    def test_defaults_fill_nested_sections(self, config):
        loaded = self._load(
            config, "delivery:\n  post_processing:\n    enabled: true\n")
        assert loaded.get("delivery.post_processing") == {
            "enabled": True, "command": "", "fail_on_error": False}

    def test_invalid_value_is_reported_and_kept(self, config):
        loaded = self._load(config, "email:\n  smtp_port: nope\n")
        assert loaded.load_error is None
        assert loaded.validation_problems == [
            "email.smtp_port: expected a whole number"]
        assert "email.smtp_port" in loaded.validation_notice
        loaded.save()
        loaded.reload()
        assert loaded.get("email.smtp_port") == "nope"

    def test_unknown_keys_survive_a_save(self, config):
        loaded = self._load(
            config, "future:\n  flag: 1\ndelivery:\n  new_option: x\n")
        assert loaded.validation_problems == []
        loaded.save()
        loaded.reload()
        assert loaded.get("future.flag") == 1
        assert loaded.get("delivery.new_option") == "x"

    def test_problems_never_contain_the_value(self, config):
        loaded = self._load(
            config,
            "email:\n  app_password: 987654321\n"
            "gui:\n  network_check_hosts: ['user:s3cret-token@host']\n")
        notice = loaded.validation_notice
        assert "email.app_password" in notice
        assert "gui.network_check_hosts" in notice
        assert "987654321" not in notice
        assert "s3cret-token" not in notice

    def test_valid_file_has_no_notice(self, config):
        assert self._load(config, "manga: []\n").validation_notice is None


class TestTrackerSettings:
    """Tracker settings are additive: older files load unchanged."""

    @staticmethod
    def _load(config, text, **kwargs):
        from memanga.config import Config
        config.config_path.write_text(text, encoding="utf-8")
        return Config(config.config_dir, **kwargs)

    def test_file_without_trackers_gets_the_defaults(self, config):
        text = ("schema_version: 1\nmanga:\n- title: Legacy\n"
                "  url: https://mangadex.org/title/x\n  source: mangadex.org\n")
        loaded = self._load(config, text)
        assert loaded.load_error is None
        assert loaded.validation_problems == []
        assert loaded.get("trackers.auto_sync") is True
        assert loaded.get("trackers.anilist.client_id") == ""
        assert loaded.get("trackers.mal.redirect_uri") == ""
        assert loaded.get("manga") == [{"title": "Legacy",
                                        "url": "https://mangadex.org/title/x",
                                        "source": "mangadex.org"}]
        assert loaded.get("schema_version") == 1

    def test_links_and_unknown_tracker_keys_survive_a_save(self, config):
        loaded = self._load(
            config,
            "trackers:\n  future_provider:\n    client_id: x\n"
            "manga:\n- title: A\n  sources: []\n"
            "  trackers:\n    anilist:\n      id: 101\n")
        loaded.save()
        loaded.reload()
        assert loaded.get("trackers.future_provider.client_id") == "x"
        assert loaded.get("manga")[0]["trackers"] == {"anilist": {"id": 101}}

    @pytest.mark.parametrize("text, problem", [
        ("trackers: 5\n", "trackers: expected a section"),
        ("trackers:\n  anilist: []\n", "trackers.anilist: expected a section"),
    ])
    def test_broken_trackers_section_is_refused_and_kept(self, config, text, problem):
        from memanga.config import ConfigError
        with pytest.raises(ConfigError, match=problem):
            self._load(config, text)
        assert config.config_path.read_text(encoding="utf-8") == text

    def test_empty_trackers_section_takes_its_defaults(self, config):
        loaded = self._load(config, "trackers:\n")
        assert loaded.load_error is None
        assert loaded.get("trackers.mal.client_id") == ""

    def test_pasted_secret_is_never_echoed(self, config):
        secret = "AbCdEfSecretValue0123"
        loaded = self._load(
            config, f"trackers:\n  anilist:\n    client_id: {secret}\n")
        notice = loaded.validation_notice
        assert "trackers.anilist.client_id" in notice
        assert secret not in notice
        from memanga.config import parse_config_value
        with pytest.raises(ValueError) as excinfo:
            parse_config_value("trackers.anilist.client_id", secret)
        assert secret not in str(excinfo.value)
        assert "client secret" in str(excinfo.value)

    @pytest.mark.parametrize("value", [
        float("nan"), float("inf"), float("-inf"), 10 ** 400])
    def test_threshold_must_be_a_finite_number_in_range(self, value):
        from memanga.config import config_value_problem
        assert config_value_problem(
            "partial_chapters.threshold_percent", value)

    def test_nan_threshold_does_not_allow_every_page_to_fail(self, config):
        loaded = self._load(
            config, "partial_chapters:\n  threshold_percent: .nan\n")
        assert loaded.partial_threshold == 5.0

    @pytest.mark.parametrize("value", [
        float("inf"), float("-inf"), 10 ** 400,
    ], ids=["infinity", "negative-infinity", "too-large-for-float"])
    def test_unusable_threshold_uses_the_default(self, config, value):
        config.set("partial_chapters.threshold_percent", value)
        assert config.partial_threshold == 5.0
        assert config.get("partial_chapters.threshold_percent") == value

    @pytest.mark.parametrize("key,name", [
        ("reader.remove_after_read", "reader_remove_after_read"),
        ("cron.enabled", "cron_enabled"),
    ], ids=["reader", "cron"])
    def test_flag_is_only_on_for_a_real_true(self, config, key, name):
        for value in ("no", "false", 1):
            config.set(key, value)
            assert getattr(config, name) is False
            assert config.get(key) == value
        config.set(key, True)
        assert getattr(config, name) is True


class TestTypedDelivery:
    """Issue #293: ``Config.delivery`` is the checked view of delivery.*."""

    def test_defaults(self, config):
        from memanga.config import PostProcessingSettings
        delivery = config.delivery
        assert delivery.mode == "local"
        assert delivery.download_dir == config.download_dir
        assert delivery.delete_after_send is False
        assert delivery.output_format == "pdf"
        assert delivery.naming_template == "{title} - Chapter {chapter}"
        assert delivery.post_processing == PostProcessingSettings()

    @pytest.mark.parametrize("key,value,field,expected", [
        # Truthy text must never delete a file.
        ("delivery.delete_after_send", "no", "delete_after_send", False),
        ("delivery.mode", "fax", "mode", "local"),
        ("delivery.output_format", "mobi", "output_format", "pdf"),
        ("delivery.naming_template", 5, "naming_template",
         "{title} - Chapter {chapter}"),
        ("delivery.naming_template", "  ", "naming_template",
         "{title} - Chapter {chapter}"),
    ])
    def test_invalid_value_reads_as_the_default(self, config, key, value,
                                                field, expected):
        config.set(key, value)
        assert getattr(config.delivery, field) == expected
        # The stored value is not touched.
        assert config.get(key) == value

    @pytest.mark.parametrize("raw", [
        {"enabled": "false", "command": "run"},
        {"enabled": 1, "command": "run"},
        {"enabled": None, "command": "run"},
        "oops",
        None,
    ])
    def test_post_processing_stays_off_for_bad_values(self, raw):
        from memanga.config import PostProcessingSettings
        assert PostProcessingSettings.from_mapping(raw).enabled is False

    def test_post_processing_bad_fields_read_as_unset(self):
        from memanga.config import PostProcessingSettings
        settings = PostProcessingSettings.from_mapping(
            {"enabled": True, "command": ["run"], "fail_on_error": "yes"})
        assert settings == PostProcessingSettings(enabled=True)

    def test_command_is_not_in_the_repr(self):
        from memanga.config import PostProcessingSettings
        settings = PostProcessingSettings(enabled=True, command="run --token x")
        assert "--token" not in repr(settings)

    @pytest.mark.parametrize("value", ["", "   ", 5, ["a"]])
    def test_bad_download_dir_is_not_the_current_directory(self, config, value):
        config.set("delivery.download_dir", value)
        assert config.download_dir == config.config_dir / "downloads"
        assert config.delivery.download_dir == config.download_dir

    def test_unresolvable_download_dir_does_not_hide_other_settings(
            self, config, monkeypatch):
        from memanga import config as config_mod

        def no_home(self):
            raise RuntimeError("Could not determine home directory.")
        config.set("delivery.delete_after_send", True)
        monkeypatch.setattr(config_mod.Path, "expanduser", no_home)
        delivery = config.delivery
        assert delivery.download_dir is None
        assert delivery.delete_after_send is True

    def test_follows_set_reload_and_reset(self, config):
        config.set("delivery.output_format", "epub")
        assert config.delivery.output_format == "epub"
        config.save()
        config.set("delivery.output_format", "cbz")
        assert config.delivery.output_format == "cbz"
        config.reload()
        assert config.delivery.output_format == "epub"
        config.reset()
        assert config.delivery.output_format == "pdf"

    def test_is_read_only(self, config):
        import dataclasses
        with pytest.raises(dataclasses.FrozenInstanceError):
            config.delivery.mode = "email"
        with pytest.raises(dataclasses.FrozenInstanceError):
            config.delivery.post_processing.enabled = True

    def test_fields_match_the_schema(self):
        from dataclasses import fields
        from memanga.config import (CONFIG_KEYS, DeliverySettings,
                                    PostProcessingSettings)
        names = {f"delivery.{f.name}" for f in fields(DeliverySettings)
                 if f.name != "post_processing"}
        names |= {f"delivery.post_processing.{f.name}"
                  for f in fields(PostProcessingSettings)}
        assert names == {k for k in CONFIG_KEYS if k.startswith("delivery.")}

    def test_post_processing_defaults_match_the_config_defaults(self, config):
        from dataclasses import asdict
        from memanga.config import PostProcessingSettings
        assert (asdict(PostProcessingSettings())
                == config._default_config()["delivery"]["post_processing"])


class TestReaderOptionKeys:
    """Global defaults of the reader's View options."""

    KEYS = {
        "reader.direction": ("choice", ("rtl", "ltr"), "rtl"),
        "reader.fit": ("choice", ("page", "width", "height", "original"),
                       "page"),
        "reader.cover_alone": ("bool", None, True),
        "reader.strip_width": ("choice",
                               ("narrow", "medium", "wide", "window"),
                               "medium"),
        "reader.page_gap": ("choice", ("none", "small"), "none"),
        "reader.click_zones": ("bool", None, True),
    }

    def test_defaults_kinds_and_choices(self, config):
        from memanga.config import CONFIG_KEYS, config_key_spec
        defaults = config._default_config()["reader"]
        for key, (kind, choices, default) in self.KEYS.items():
            assert key in CONFIG_KEYS
            spec = config_key_spec(key)
            assert spec["kind"] == kind
            if choices is not None:
                assert tuple(spec["choices"]) == choices
            assert defaults[key.split(".", 1)[1]] == default
            assert config._known(key) == default

    @pytest.mark.parametrize("key,text,expected", [
        ("reader.direction", "ltr", "ltr"),
        ("reader.fit", "height", "height"),
        ("reader.cover_alone", "off", False),
        ("reader.strip_width", "window", "window"),
        ("reader.page_gap", "small", "small"),
        ("reader.click_zones", "no", False),
        ("reader.read_online", "off", False),
        ("gui.reader_view_mode", "double", "double"),
        ("gui.view_mode", "list", "list"),
    ])
    def test_set_accepts_valid_values(self, key, text, expected):
        from memanga.config import parse_config_value
        value = parse_config_value(key, text)
        assert value == expected
        assert type(value) is type(expected)

    @pytest.mark.parametrize("key,text", [
        ("reader.direction", "up"),
        ("reader.fit", "stretch"),
        ("reader.cover_alone", "maybe"),
        ("reader.strip_width", "huge"),
        ("reader.page_gap", "large"),
        ("reader.click_zones", "sometimes"),
        ("reader.read_online", "maybe"),
        ("gui.reader_view_mode", "webtoon"),
        ("gui.view_mode", "table"),
    ])
    def test_set_refuses_invalid_values(self, key, text):
        from memanga.config import parse_config_value
        with pytest.raises(ValueError):
            parse_config_value(key, text)

    def test_invalid_stored_value_reads_as_the_default(self, config):
        config.set("reader.direction", "sideways")
        config.set("reader.cover_alone", "yes")
        assert config._known("reader.direction") == "rtl"
        assert config._known("reader.cover_alone") is True
