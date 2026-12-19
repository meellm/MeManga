"""The system's quit goes through the window's close: refused while the
window stays open, passed on once it closed. A plain object stands in for
the application (the filter is installed on it only) and a fake window
answers the close; no engine."""

from __future__ import annotations

import logging

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QObject

from memanga.gui.quick.platform.quit_route import QuitRoute


class Window(QObject):
    """Answers ``close`` with ``accept`` and counts the calls."""

    def __init__(self, *, visible=True, accept=True, fails=False):
        super().__init__()
        self.visible, self.accept, self.fails = visible, accept, fails
        self.closes = 0

    def isVisible(self):  # noqa: N802 (Qt's name)
        return self.visible

    def close(self):
        self.closes += 1
        if self.fails:
            raise RuntimeError("the window is gone")
        if self.accept:
            self.visible = False
        return self.accept


class App(QObject):
    """Records the events that reach it past the filters."""

    def __init__(self):
        super().__init__()
        self.reached = []

    def event(self, event):
        self.reached.append(event.type())
        return super().event(event)


def _quit(app):
    event = QEvent(QEvent.Type.Quit)
    QCoreApplication.sendEvent(app, event)
    return event.isAccepted()


@pytest.fixture
def app(qapp):
    return App()


def test_a_window_that_stays_open_refuses_the_quit(app):
    window = Window(accept=False)
    route = QuitRoute(window, app)
    assert _quit(app) is False
    assert window.closes == 1 and window.visible is True
    assert app.reached == []  # the quit goes no further
    assert route.parent() is window  # it goes with its window


def test_a_window_that_closes_lets_the_quit_go_on(app):
    window = Window()
    QuitRoute(window, app)
    assert _quit(app) is True
    assert window.closes == 1 and window.visible is False
    assert app.reached == [QEvent.Type.Quit]


def test_a_hidden_window_is_not_asked(app):
    window = Window(visible=False)
    QuitRoute(window, app)
    assert _quit(app) is True
    assert window.closes == 0


def test_a_failing_window_never_keeps_the_quit_back(app, caplog):
    window = Window(fails=True)
    QuitRoute(window, app)
    with caplog.at_level(logging.ERROR, logger="memanga.gui.quick"):
        assert _quit(app) is True
    assert "The quit could not ask the window first" in caplog.text
    assert app.reached == [QEvent.Type.Quit]


def test_other_events_pass_without_asking_the_window(app):
    window = Window(accept=False)
    QuitRoute(window, app)
    QCoreApplication.sendEvent(app, QEvent(QEvent.Type.User))
    assert window.closes == 0
    assert app.reached == [QEvent.Type.User]
