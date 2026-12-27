"""The end of a run of the window when something in it fails."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from PySide6.QtQml import QQmlApplicationEngine

from memanga.gui.quick import launch, runtime


def test_a_window_that_cannot_draw_ends_the_run_when_the_marker_cannot_be_cleared(monkeypatch):
    def full(settings):
        raise OSError("disk full")

    monkeypatch.setattr(launch, "mark_started", full)
    quits = []
    watch = launch.DrawWatch(None, quit=quits.append)
    with pytest.raises(OSError):
        watch.report(None, "no graphics")
    assert quits == [1] and watch.failed


def bare_window():
    engine = QQmlApplicationEngine()
    engine.loadData(b"import QtQuick\nWindow {}")
    return engine, []


def test_the_window_is_cleaned_up_whatever_the_last_message_does(monkeypatch, qapp, config, state):
    def broken(services):
        raise ValueError("a mistake in the message")

    disposed = []
    dispose = launch._dispose
    monkeypatch.setattr(launch, "tell_last_save_failure", broken)
    monkeypatch.setattr(launch, "_dispose", lambda engine: (disposed.append(1), dispose(engine)))
    monkeypatch.setattr(launch, "start_work_folder", lambda services: None)
    monkeypatch.setattr(launch, "build_engine", bare_window)
    with pytest.raises(ValueError, match="a mistake"):
        launch._run(SimpleNamespace(exec=lambda: 0), config, state, None)
    assert disposed == [1]
    with pytest.raises(RuntimeError):
        runtime.services()


def test_the_run_waits_for_late_jobs_after_everything_else(monkeypatch, qapp, config, state):
    order = []
    dispose = launch._dispose
    monkeypatch.setattr(launch, "tell_last_save_failure", lambda services: order.append("told"))
    monkeypatch.setattr(launch, "_dispose", lambda engine: (order.append("disposed"), dispose(engine)))
    monkeypatch.setattr(launch.AppController, "wait_for_jobs", lambda self: order.append("waited"))
    monkeypatch.setattr(launch, "start_work_folder", lambda services: None)
    monkeypatch.setattr(launch, "build_engine", bare_window)
    assert launch._run(SimpleNamespace(exec=lambda: 4), config, state, None) == 4
    assert order == ["told", "disposed", "waited"]


def test_a_window_that_does_not_load_waits_for_its_jobs_too(monkeypatch, qapp, config, state):
    waited = []
    monkeypatch.setattr(launch.AppController, "wait_for_jobs", lambda self: waited.append(1))
    monkeypatch.setattr(launch, "build_engine", lambda: (QQmlApplicationEngine(), ["broken"]))
    assert launch._run(SimpleNamespace(), config, state, None) is None
    assert waited == [1]
