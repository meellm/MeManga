"""Qt's own messages while the Qt Quick interface runs: they go to the log
(``memanga.gui.quick.launch``)."""

from __future__ import annotations

import logging
import types

import pytest
from PySide6.QtCore import QtMsgType, qWarning

from memanga.gui.quick import launch


def _context(file=None, line=0):
    return types.SimpleNamespace(file=file, line=line, category="qml", function=None)


@pytest.mark.parametrize("kind, level", [
    (QtMsgType.QtDebugMsg, logging.DEBUG),
    (QtMsgType.QtInfoMsg, logging.INFO),
    (QtMsgType.QtWarningMsg, logging.WARNING),
    (QtMsgType.QtCriticalMsg, logging.ERROR),
    (QtMsgType.QtFatalMsg, logging.ERROR),
])
def test_a_qt_message_is_logged_at_its_level(caplog, kind, level):
    caplog.set_level(logging.DEBUG, logger="memanga.qt")
    launch.log_qt_message(kind, _context(), "100% broken")
    assert caplog.record_tuples == [("memanga.qt", level, "100% broken")]


def test_the_place_is_named_once(caplog):
    launch.log_qt_message(QtMsgType.QtWarningMsg, _context("qrc:/Main.qml", 12), "no such property")
    launch.log_qt_message(QtMsgType.QtWarningMsg, _context("qrc:/Main.qml", 12),
                          "qrc:/Main.qml:12: no such property")
    assert [r.getMessage() for r in caplog.records] == [
        "no such property (qrc:/Main.qml:12)", "qrc:/Main.qml:12: no such property"]


def test_messages_are_logged_while_the_interface_runs(monkeypatch, caplog):
    def running(*args):
        qWarning("from Qt")
        return 3
    monkeypatch.setattr(launch, "_run", running)
    assert launch.run(None, None, None) == 3
    assert ("memanga.qt", logging.WARNING, "from Qt") in caplog.record_tuples


def test_the_handler_before_is_put_back(monkeypatch):
    installed = []
    monkeypatch.setattr(launch, "qInstallMessageHandler",
                        lambda handler: installed.append(handler) or "the one before")

    def broken(*args):
        raise RuntimeError("no window")
    monkeypatch.setattr(launch, "_run", broken)
    with pytest.raises(RuntimeError):
        launch.run(None, None, None)
    assert installed == [launch.log_qt_message, "the one before"]
