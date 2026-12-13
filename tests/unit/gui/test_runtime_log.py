"""``runtime.log`` on every launch (memanga/gui/runtime_log.py): which
standard streams are taken over, and that the log records reach the file
in each case. Rotation and moving are in test_main_entry.py."""

from __future__ import annotations

import logging
import os
import sys
from contextlib import contextmanager

import pytest

from memanga import gui, output
from memanga.gui import runtime_log
from memanga.gui.runtime_log import RuntimeLog, is_usable


@pytest.fixture
def session(monkeypatch):
    """A fresh log for this test. Its process-wide effects are undone: the
    log handlers, the mover and the folder lock. ``session.replaced`` lists
    the standard descriptors it replaced (see ``_streams``)."""
    log = RuntimeLog()
    log.replaced = []
    monkeypatch.setattr(gui, "_runtime_log_mover", None)
    monkeypatch.setattr(runtime_log, "session", log)
    yield log
    output.reset_logging()
    if log.file is not None:
        log.file.close()
    if log.lock is not None:
        log.lock.release()


@contextmanager
def _streams(session, stdin, stdout, stderr):
    """Start with these standard streams; descriptors 0 to 2 are recorded,
    not replaced.

    A context manager inside the test, not a fixture: pytest's capture sets
    ``sys.stdout`` and ``sys.stderr`` again between a fixture's setup and
    the test, and uses ``os.dup2`` itself.
    """
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(os, "dup2", lambda fd, target: session.replaced.append(target))
        patch.setattr(sys, "stdin", stdin)
        patch.setattr(sys, "stdout", stdout)
        patch.setattr(sys, "stderr", stderr)
        try:
            yield
        finally:
            if sys.stdin is not stdin:
                sys.stdin.close()


@contextmanager
def _terminal(session, tmp_path):
    """Standard streams somebody reads; gives the file behind them."""
    path = tmp_path / "terminal.txt"
    with open(os.devnull, encoding="utf-8") as stdin, \
            open(path, "w", encoding="utf-8", buffering=1) as stream, \
            _streams(session, stdin, stream, stream):
        yield path


@contextmanager
def _no_streams(session):
    """A windowed start on Windows."""
    with _streams(session, None, None, None):
        yield


@contextmanager
def _null_device(session):
    """A start from a desktop on macOS and Linux."""
    with open(os.devnull, encoding="utf-8") as stdin, \
            open(os.devnull, "w", encoding="utf-8") as null, \
            _streams(session, stdin, null, null):
        yield


posix_only = pytest.mark.skipif(os.name != "posix", reason="the null device check is POSIX only")
no_terminal = pytest.mark.parametrize("desktop", [
    pytest.param(_no_streams, id="no streams"),
    pytest.param(_null_device, id="null device", marks=posix_only),
])


def _configure():
    output.configure_logging(logging.INFO, timestamps=True)


def _text(folder):
    return (folder / "runtime.log").read_text(encoding="utf-8")


def _own_handlers():
    return [h for h in logging.getLogger().handlers
            if getattr(h, output._OWN_HANDLER, False)]


def test_a_stream_somebody_can_read_is_usable(tmp_path):
    with open(tmp_path / "out.txt", "w", encoding="utf-8") as stream:
        assert is_usable(stream)
    assert not is_usable(stream)  # closed


def test_a_pipe_is_usable():
    read, write = os.pipe()
    with os.fdopen(read, encoding="utf-8"), os.fdopen(write, "w", encoding="utf-8") as stream:
        assert is_usable(stream)


def test_a_missing_stream_is_not_usable():
    assert not is_usable(None)
    assert not is_usable(object())


@posix_only
def test_the_null_device_is_not_usable():
    with open(os.devnull, "w", encoding="utf-8") as stream:
        assert not is_usable(stream)


def test_a_start_from_a_terminal_writes_the_log_too(session, tmp_path):
    folder = tmp_path / "config"
    with _terminal(session, tmp_path) as terminal:
        before = sys.stdout, sys.stderr
        _configure()
        session.start(folder)

        logging.getLogger("memanga.x").warning("a record password=hunter2")

        assert sys.stdout is before[0] and sys.stderr is before[1]
    assert session.replaced == []
    for text in (_text(folder), terminal.read_text(encoding="utf-8")):
        assert text.count("a record") == 1
        assert "hunter2" not in text
    assert session.lock.acquired


@no_terminal
def test_a_start_from_a_desktop_sends_the_streams_to_the_log(session, desktop, tmp_path):
    folder = tmp_path / "config"
    with desktop(session):
        _configure()
        session.start(folder)

        print("a line")
        logging.getLogger("memanga.x").warning("a record")

        assert sys.stdout is session.file and sys.stderr is session.file
    assert {1, 2} <= set(session.replaced)
    text = _text(folder)
    assert "a line" in text
    # One handler: stderr is the log.
    assert text.count("a record") == 1 and session.handler is None


@posix_only
def test_only_the_lost_stream_is_replaced(session, tmp_path):
    folder = tmp_path / "config"
    with _terminal(session, tmp_path) as terminal, \
            open(os.devnull, "w", encoding="utf-8") as null:
        stderr = sys.stderr
        with _streams(session, sys.stdin, null, stderr):
            _configure()
            session.start(folder)
            logging.getLogger("memanga.x").warning("a record")
            assert sys.stdout is session.file and sys.stderr is stderr
    assert session.replaced == [1]
    assert _text(folder).count("a record") == 1
    assert terminal.read_text(encoding="utf-8").count("a record") == 1


@no_terminal
def test_the_repair_before_the_logging_setup_is_kept(session, desktop, tmp_path):
    """The packaged app's order: streams, logging, log."""
    folder = tmp_path / "config"
    with desktop(session):
        assert session.repair_std_streams(lambda: folder)
        log = session.file
        _configure()
        session.start(folder)
        assert log is not None and session.file is log
        assert len(_own_handlers()) == 1
        logging.getLogger("memanga.x").warning("a record")
    assert _text(folder).count("a record") == 1
    assert not (folder / "runtime.log.1").exists()


def test_usable_streams_need_no_repair_and_no_folder(session, tmp_path):
    def folder():
        raise AssertionError("the folder is not needed")
    with _terminal(session, tmp_path):
        assert session.repair_std_streams(folder) is False
    assert session.file is None and session.replaced == []


def test_a_second_start_in_the_process_changes_nothing(session, tmp_path):
    folder = tmp_path / "config"
    with _terminal(session, tmp_path):
        _configure()
        session.start(folder)
        handlers = _own_handlers()
        session.start(folder)
        session.start(tmp_path / "other")
        assert _own_handlers() == handlers
    assert not (folder / "runtime.log.1").exists()
    assert not (tmp_path / "other").exists()


def test_each_launch_keeps_the_one_before(session, tmp_path):
    folder = tmp_path / "config"
    folder.mkdir()
    (folder / "runtime.log").write_text("earlier\n", encoding="utf-8")
    with _terminal(session, tmp_path):
        session.start(folder)
    assert (folder / "runtime.log.1").read_text(encoding="utf-8") == "earlier\n"
    assert "earlier" not in _text(folder)


def test_a_launch_beside_a_running_one_appends(session, tmp_path, lock_holder):
    folder = tmp_path / "config"
    folder.mkdir()
    (folder / "runtime.log").write_text("running\n", encoding="utf-8")
    lock_holder.hold(folder)
    with _terminal(session, tmp_path):
        _configure()
        session.start(folder)
        logging.getLogger("memanga.x").warning("second launch")
    assert _text(folder).startswith("running\n") and "second launch" in _text(folder)
    assert session.lock is None


def test_without_a_log_file_the_app_starts_with_one_warning(session, tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("", encoding="utf-8")
    with _terminal(session, tmp_path) as terminal:
        _configure()
        session.start(blocker / "config")  # a folder that cannot be made
    assert session.file is None and session.handler is None
    assert terminal.read_text(encoding="utf-8").count("No runtime.log in") == 1


def test_an_unexpected_failure_does_not_stop_the_start(session, tmp_path, monkeypatch):
    def broken(config_dir):
        raise RuntimeError("no log today")
    monkeypatch.setattr(session, "start", broken)
    with _terminal(session, tmp_path) as terminal:
        _configure()
        gui._ensure_runtime_log(tmp_path)
    assert "no log today" in terminal.read_text(encoding="utf-8")


def test_the_records_follow_the_log_to_another_folder(session, tmp_path):
    old, new = tmp_path / "old", tmp_path / "new"
    with _terminal(session, tmp_path):
        _configure()
        gui._ensure_runtime_log(old)
        first = session.file
        try:
            gui._follow_runtime_log(new)
            logging.getLogger("memanga.x").warning("after the move")
        finally:
            first.close()
    assert "after the move" in _text(new)
    assert "after the move" not in _text(old)
    assert session.lock.config_dir == new
