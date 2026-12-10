"""Tests for memanga.gui._subprocess.

open_in_file_manager is the cross-platform "reveal this folder" helper
behind the Downloads/Settings folder buttons (issue #39). The Windows
path must use os.startfile rather than launching Explorer with the
console-hiding flags, which suppressed Explorer's window.
"""

from __future__ import annotations

import os
import threading

import memanga.gui._subprocess as sp
from memanga.gui._subprocess import open_in_file_manager


class Process:
    """A started opener that runs until ``exited`` is set."""

    started = []

    def __init__(self, args, **kwargs):
        self.args, self.kwargs = args, kwargs
        self.exited = threading.Event()
        self.waited = threading.Event()
        Process.started.append(self)

    def wait(self):
        self.waited.set()
        self.exited.wait(5)
        return 0


def _starts(monkeypatch):
    Process.started = []
    monkeypatch.setattr(sp.subprocess, "Popen", Process)

    def _no_wait(*a, **k):
        raise AssertionError("must not wait for the opener")
    monkeypatch.setattr(sp.subprocess, "run", _no_wait)
    return Process.started


class TestOpenInFileManager:
    def test_opens_existing_dir_linux(self, tmp_path, monkeypatch):
        started = _starts(monkeypatch)
        monkeypatch.setattr(sp.sys, "platform", "linux")
        assert open_in_file_manager(tmp_path) is True
        assert [p.args for p in started] == [["xdg-open", str(tmp_path)]]
        started[0].exited.set()

    def test_opens_dir_macos(self, tmp_path, monkeypatch):
        started = _starts(monkeypatch)
        monkeypatch.setattr(sp.sys, "platform", "darwin")
        assert open_in_file_manager(tmp_path) is True
        assert [p.args for p in started] == [["open", str(tmp_path)]]
        started[0].exited.set()

    def test_returns_while_the_file_manager_still_runs(self, tmp_path, monkeypatch):
        # xdg-open stays until the file manager it started is closed when
        # none was running: the GUI must not wait for it.
        started = _starts(monkeypatch)
        monkeypatch.setattr(sp.sys, "platform", "linux")
        assert open_in_file_manager(tmp_path) is True
        (process,) = started
        assert not process.exited.is_set()
        # Its own session, no terminal streams, and a thread reaps it.
        assert process.kwargs["start_new_session"] is True
        assert process.kwargs["stdin"] is sp.subprocess.DEVNULL
        assert process.waited.wait(5)
        process.exited.set()

    def test_windows_uses_startfile_not_explorer_subprocess(self, tmp_path,
                                                             monkeypatch):
        seen = []
        monkeypatch.setattr(sp.sys, "platform", "win32")
        monkeypatch.setattr(os, "startfile", lambda p: seen.append(p),
                            raising=False)
        # Any subprocess launch on the Windows path would be the bug.
        def _no_subprocess(*a, **k):
            raise AssertionError("must not spawn a subprocess on Windows")
        monkeypatch.setattr(sp.subprocess, "run", _no_subprocess)
        monkeypatch.setattr(sp.subprocess, "Popen", _no_subprocess)
        assert open_in_file_manager(tmp_path) is True
        assert seen == [str(tmp_path)]

    def test_creates_missing_directory(self, tmp_path, monkeypatch):
        target = tmp_path / "downloads" / "MeManga"
        started = _starts(monkeypatch)
        monkeypatch.setattr(sp.sys, "platform", "linux")
        assert open_in_file_manager(target) is True
        assert target.is_dir()
        started[0].exited.set()

    def test_returns_false_when_opener_raises(self, tmp_path, monkeypatch):
        monkeypatch.setattr(sp.sys, "platform", "linux")

        def _boom(*a, **k):
            raise OSError("no file manager")

        monkeypatch.setattr(sp.subprocess, "Popen", _boom)
        assert open_in_file_manager(tmp_path) is False
