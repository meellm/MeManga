"""The native window-chrome tier: the system frame stays, so QML draws no
window buttons and reserves no space; fullscreen gives back the state the
window had. A fake window, no QML engine."""

from __future__ import annotations

from PySide6.QtCore import QObject, Qt, Signal

from memanga.gui.quick.platform.chrome import WindowChrome

_STATE = Qt.WindowState


class FakeWindow(QObject):
    """The window states and the show calls of a QWindow; each show
    replaces the states (a platform that drops maximised in fullscreen)."""

    windowStateChanged = Signal(object)

    def __init__(self, states=_STATE.WindowNoState):
        super().__init__()
        self.states = states
        self.calls = []

    def windowStates(self):  # noqa: N802 (QWindow's name)
        return self.states

    def set_states(self, states):
        self.states = states
        self.windowStateChanged.emit(states)

    def _show(self, name, states):
        self.calls.append(name)
        self.set_states(states)

    def showFullScreen(self):  # noqa: N802
        self._show("showFullScreen", _STATE.WindowFullScreen)

    def showMaximized(self):  # noqa: N802
        self._show("showMaximized", _STATE.WindowMaximized)

    def showNormal(self):  # noqa: N802
        self._show("showNormal", _STATE.WindowNoState)


def _attached(states=_STATE.WindowNoState):
    chrome, window = WindowChrome(), FakeWindow(states)
    chrome.attach(window)
    return chrome, window


def test_native_mode_draws_no_buttons_and_no_insets():
    chrome = WindowChrome()
    assert chrome.mode == "native"
    assert chrome.leftInset == 0
    assert chrome.rightInset == 0
    assert chrome.showWindowButtons is False
    assert chrome.frameless is False
    assert chrome.readerLeftInset == 0
    assert chrome.readerRightInset == 0
    assert chrome.buttonSide == "right"
    assert chrome.fallback == ""
    assert chrome.maximized is False
    assert chrome.fullscreen is False
    assert chrome.minimized is False


def test_slots_do_nothing_without_a_window():
    chrome = WindowChrome()
    seen = []
    chrome.changed.connect(lambda: seen.append(True))
    chrome.minimize()
    chrome.toggleMaximize()
    chrome.close()
    failed = []
    chrome.failed.connect(failed.append)
    assert chrome.startMove() is False
    assert chrome.startResize(1) is False
    chrome.setFullscreen(True)
    chrome.setFullscreen(False)
    assert seen == []
    # Without a window nothing was refused.
    assert failed == []
    assert chrome.maximized is False


# S60-28 (test_a_maximized_window_is_maximized_again)
def test_fullscreen_remembers_maximized():
    chrome, window = _attached(_STATE.WindowMaximized)
    chrome.setFullscreen(True)
    assert window.calls == ["showFullScreen"]
    assert chrome.fullscreen is True and chrome.maximized is False
    chrome.setFullscreen(True)  # already fullscreen
    assert window.calls == ["showFullScreen"]
    chrome.setFullscreen(False)
    assert window.calls == ["showFullScreen", "showMaximized"]
    assert chrome.maximized is True
    chrome, window = _attached()
    chrome.setFullscreen(True)
    chrome.setFullscreen(False)
    assert window.calls == ["showFullScreen", "showNormal"]
    assert chrome.fullscreen is False


# S60-29
def test_leaving_a_window_that_is_not_fullscreen_changes_nothing():
    chrome, window = _attached(_STATE.WindowMaximized)
    chrome.setFullscreen(False)
    assert window.calls == []
    chrome.setFullscreen(True)
    window.set_states(_STATE.WindowNoState)  # the window system ended it
    chrome.setFullscreen(False)
    assert window.calls == ["showFullScreen"]


def test_minimized_follows_the_window():
    chrome, window = _attached()
    seen = []
    chrome.changed.connect(lambda: seen.append(True))
    window.set_states(_STATE.WindowMinimized | _STATE.WindowFullScreen)
    assert chrome.minimized is True and chrome.fullscreen is True
    assert seen == [True]
    window.set_states(_STATE.WindowFullScreen)
    assert chrome.minimized is False
