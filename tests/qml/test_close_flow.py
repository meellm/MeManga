"""Closing the window (S44: SH21, SH24) at 1100 x 750: the window asks
``App.closeFlow`` and stays open while it refuses, and the closing wait
has no button, shows what is finishing and stays on Esc. There the flow
is a stand-in whose ``request`` answers what the test says. The system's
quit (S99) goes through the real flow over a fake controller."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from PySide6.QtCore import Slot

from memanga.gui.quick.core.close import ALLOWED, ASKING_DOWNLOADS, IDLE, WAIT_KIND, CloseFlow
from memanga.gui.workers import close_downloads_text, closing_wait_text

from .test_edit_series_dialog import wait_depth, wait_dialog
from .test_library_shelf import _activate, _key, _scene


class Asked(CloseFlow):
    """``request`` records each call and answers ``allow``; ``show``
    sets the wait's text."""

    def __init__(self, dialogs):
        super().__init__(SimpleNamespace(), dialogs, save_reading_position=lambda: None,
                         close_window=lambda: None)
        self.allow = False
        self.asked = 0

    @Slot(result=bool)
    def request(self):
        self.asked += 1
        return self.allow

    def show(self, text):
        self._wait_text = text
        self.changed.emit()


@pytest.fixture
def flow(quick_services):
    """Installed before the window is built (ask for it before
    ``quick_window``); the window may close at the end."""
    made = Asked(quick_services.dialogs)
    quick_services.close_flow = made
    yield made
    made.allow = True


@pytest.fixture
def keep_app():
    """Closing the only window must not end the test's application."""
    from PySide6.QtGui import QGuiApplication

    before = QGuiApplication.quitOnLastWindowClosed()
    QGuiApplication.setQuitOnLastWindowClosed(False)
    yield
    QGuiApplication.setQuitOnLastWindowClosed(before)


# 12
def test_the_window_closes_only_when_the_flow_allows(qtbot, flow, keep_app, quick_window):
    window = quick_window.window
    qtbot.waitUntil(window.isVisible, timeout=2000)
    window.close()
    qtbot.wait(50)
    assert flow.asked == 1
    assert window.isVisible() is True
    window.close()
    assert flow.asked == 2 and window.isVisible() is True
    flow.allow = True
    window.close()
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=2000)
    assert flow.asked == 3


# 13
def test_the_wait_has_no_button_shows_its_text_and_stays_on_escape(qtbot, flow, quick_window,
                                                                   find, assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    dialogs = quick_window.services.dialogs
    flow.show(closing_wait_text(2, 1))
    serial = dialogs.open(WAIT_KIND)
    dialog = wait_dialog(qtbot, quick_window, find, "closingWaitLoader", "closingWaitDialog")
    panel = find(dialog, "dialogPanel")
    assert panel.property("width") == pytest.approx(460, abs=0.5)
    assert _scene(panel).x() == pytest.approx(320, abs=1)
    assert find(dialog, "dialogTitle").property("text") == "Closing MeManga"
    assert find(dialog, "dialogClose").isVisible() is False
    text = find(dialog, "closingWaitText")
    assert text.property("text") == closing_wait_text(2, 1)
    assert _scene(text).x() == pytest.approx(348, abs=1)
    assert text.property("width") == pytest.approx(404, abs=1)
    bar = find(dialog, "closingWaitBar")
    assert (bar.isVisible(), bar.property("height")) == (True, pytest.approx(6))
    assert bar.property("indeterminate") is True
    assert _scene(bar).y() - (_scene(text).y() + text.property("height")) == pytest.approx(
        14, abs=1)
    _key(quick_window, Qt.Key.Key_Escape)
    qtbot.wait(100)
    assert (dialogs.depth, dialogs.kind) == (1, WAIT_KIND)
    assert dialog.property("opened") is True
    flow.show(closing_wait_text(1, 0))
    qtbot.waitUntil(lambda: text.property("text") == closing_wait_text(1, 0), timeout=2000)
    dialogs.accept(serial)
    wait_depth(qtbot, quick_window, 0)
    assert_quiet(quick_window)


def test_the_tab_walk_stays_in_the_wait(qtbot, flow, quick_window, find, dialog_walk,
                                        assert_quiet):
    _activate(qtbot, quick_window)
    flow.show(closing_wait_text(2, 1))
    quick_window.services.dialogs.open(WAIT_KIND)
    dialog = wait_dialog(qtbot, quick_window, find, "closingWaitLoader", "closingWaitDialog")
    assert dialog_walk(quick_window, dialog)[0] == "closingWaitText"
    assert_quiet(quick_window)


# S99: Cmd+Q, the Dock's Quit and a logout reach the application as a quit
# event; Qt then asks every window to close.

@pytest.fixture
def downloads(quick_services):
    """The real flow over a fake controller; the counts of its download
    work, changed by the test. Ask for it before ``quick_window``."""
    counts = {"running": 0, "waiting": 0, "listing": 0}

    def saved():
        return True

    controller = SimpleNamespace(
        closing=False, download_work=lambda: dict(counts), owned_settled=lambda: True,
        owned_jobs=lambda: (0, 0), worker=SimpleNamespace(stop_downloads=lambda: None),
        config=SimpleNamespace(flush_pending=saved),
        state=SimpleNamespace(flush_pending=saved, load_error=None))
    quick_services.close_flow = CloseFlow(
        controller, quick_services.dialogs, save_reading_position=lambda: None,
        close_window=quick_services.chrome.close)
    yield counts
    quick_services.close_flow.deleteLater()


def _quit(qapp):
    """Sends the quit event; whether it was accepted. Inside the running
    application, as the system does: an accepted one ends the event loop,
    and outside ``exec`` Qt would end every later loop of the process."""
    from PySide6.QtCore import QCoreApplication, QEvent, QTimer

    answers = []

    def send():
        try:
            event = QEvent(QEvent.Type.Quit)
            QCoreApplication.sendEvent(qapp, event)
            answers.append(event.isAccepted())
        finally:
            qapp.exit(0)

    QTimer.singleShot(0, send)
    qapp.exec()
    return answers == [True]


def test_a_quit_while_downloading_is_refused_and_asks(qapp, qtbot, downloads, keep_app,
                                                      quick_window, find, assert_quiet):
    window, services = quick_window.window, quick_window.services
    flow, dialogs = services.close_flow, services.dialogs
    qtbot.waitUntil(window.isVisible, timeout=2000)
    downloads.update(running=1, waiting=2)
    assert _quit(qapp) is False
    assert window.isVisible() is True
    assert flow.property("state") == ASKING_DOWNLOADS
    assert (dialogs.depth, dialogs.kind) == (1, "confirm")
    dialog = wait_dialog(qtbot, quick_window, find, "confirmLoader", "confirmDialog")
    text = find(dialog, "confirmMessage")
    assert text.property("text") == close_downloads_text(dict(downloads, held=0))
    # The text follows the queue, in the same dialog.
    downloads.update(waiting=0)
    expected = close_downloads_text(dict(downloads, held=0))
    qtbot.waitUntil(lambda: text.property("text") == expected, timeout=2000)
    assert dialogs.cancelLabel == "Keep downloading"
    dialogs.reject(dialogs.serial)
    assert flow.property("state") == IDLE
    assert window.isVisible() is True
    downloads.update(running=0)
    assert_quiet(quick_window)


def test_a_quit_with_nothing_running_is_accepted_at_once(qapp, qtbot, downloads, keep_app,
                                                         quick_window):
    window = quick_window.window
    qtbot.waitUntil(window.isVisible, timeout=2000)
    assert _quit(qapp) is True
    assert quick_window.services.close_flow.property("state") == ALLOWED
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=2000)


def test_the_window_closes_by_itself_when_the_downloads_end(qtbot, downloads, keep_app,
                                                            quick_window):
    window, services = quick_window.window, quick_window.services
    qtbot.waitUntil(window.isVisible, timeout=2000)
    downloads.update(running=1)
    window.close()
    assert window.isVisible() is True
    downloads.update(running=0)
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=2000)
    assert services.close_flow.property("state") == ALLOWED
    assert services.dialogs.depth == 0
