"""Windows: the window stays hidden until its first frame (S112). A
window that is never shown (its id and visibility faked), a fake timer
and a recording cloak; no engine, no waits. Queued calls are delivered
with ``sendPostedEvents``. The system's cloak is never called."""

from __future__ import annotations

import ctypes
import inspect
import logging

import pytest
from PySide6.QtCore import QCoreApplication, QMetaMethod, QObject, Signal
from PySide6.QtGui import QWindow
from PySide6.QtQuick import QQuickWindow

from memanga.gui.quick import launch
from memanga.gui.quick.platform import first_frame
from memanga.gui.quick.platform.first_frame import FirstFrame, cover

_V = QWindow.Visibility
HWND = 4242


@pytest.fixture(autouse=True)
def no_system_cloak(monkeypatch):
    def refuse():
        pytest.fail("the system's cloak is not called in a test")

    monkeypatch.setattr(first_frame, "_set_window_attribute", refuse)


class Window(QQuickWindow):
    """A window that is never shown, with a fixed id and the visibility
    it is given."""

    def __init__(self):
        super().__init__()
        self.state = _V.Windowed
        self.updates = 0

    def winId(self):  # noqa: N802 (QWindow's names)
        return HWND

    def visibility(self):
        return self.state

    def update(self):
        self.updates += 1

    def show_as(self, visibility):
        self.state = visibility
        self.visibilityChanged.emit(visibility)


class Timer(QObject):
    timeout = Signal()

    def __init__(self, parent):
        super().__init__(parent)
        self.active = False
        self.single = None
        self.ms = None

    def setSingleShot(self, single):  # noqa: N802 (QTimer's names)
        self.single = single

    def setInterval(self, ms):  # noqa: N802
        self.ms = ms

    def start(self):
        self.active = True

    def stop(self):
        self.active = False

    def fire(self):
        assert self.active, "the timer is not running"
        self.active = False
        self.timeout.emit()


class Cloak:
    """Records each call; answers from ``answers`` (True once it runs
    out). An answer that is an exception is raised."""

    def __init__(self, *answers):
        self.calls = []
        self.answers = list(answers)

    def __call__(self, hwnd, on):
        self.calls.append((hwnd, on))
        answer = self.answers.pop(0) if self.answers else True
        if isinstance(answer, Exception):
            raise answer
        return answer


def _deliver():
    QCoreApplication.sendPostedEvents()


def _receivers(window):
    """How many receivers the three watched signals have. The window
    itself may have some (Qt Quick's own), so tests compare with the
    count before ``cover``."""
    signals = (window.frameSwapped, window.sceneGraphError, window.visibilityChanged)
    return tuple(window.receivers("2" + bytes(QMetaMethod.fromSignal(signal)
                                              .methodSignature()).decode())
                 for signal in signals)


def _cover(window, cloak, **kwargs):
    window.baseline = _receivers(window)
    return cover("win32", window, cloak=cloak, timer=Timer, **kwargs)


@pytest.fixture
def covered(qapp):
    window, cloak = Window(), Cloak()
    made = _cover(window, cloak)
    return window, cloak, made, made._timer


@pytest.mark.parametrize("platform", ["linux", "darwin", "cygwin"])
def test_only_windows_hides_the_window(qapp, platform):
    window, cloak = Window(), Cloak()
    assert cover(platform, window, cloak=cloak, timer=Timer) is None
    assert cloak.calls == []
    assert window.findChildren(FirstFrame) == []
    assert window.updates == 0


def test_on_windows_the_window_is_cloaked_once_and_asked_for_a_frame(covered):
    window, cloak, made, timer = covered
    assert isinstance(made, FirstFrame)
    assert made.parent() is window
    assert cloak.calls == [(HWND, True)]
    assert first_frame.LIMIT_MS == 1500
    assert (timer.active, timer.single, timer.ms) == (True, True, 1500)
    assert window.updates == 1
    # One connection on each watched signal while it waits.
    assert _receivers(window) == tuple(count + 1 for count in window.baseline)


def test_the_first_frame_shows_the_window_once(covered, caplog):
    window, cloak, _made, timer = covered
    with caplog.at_level(logging.INFO, logger="memanga.gui.quick"):
        window.frameSwapped.emit()
        _deliver()
    assert cloak.calls == [(HWND, True), (HWND, False)]
    assert not timer.active
    assert [record.getMessage().split(" (")[0] for record in caplog.records] == [
        "Window: shown after its first frame"]
    # Nothing after it changes anything.
    window.frameSwapped.emit()
    window.sceneGraphError.emit(QQuickWindow.SceneGraphError.ContextNotAvailable, "lost")
    window.show_as(_V.Hidden)
    _deliver()
    timer.timeout.emit()
    assert cloak.calls == [(HWND, True), (HWND, False)]
    # The reveal removed exactly its own connections.
    assert _receivers(window) == window.baseline


def test_without_a_frame_the_limit_shows_the_window(covered, caplog):
    window, cloak, _made, timer = covered
    with caplog.at_level(logging.INFO, logger="memanga.gui.quick"):
        timer.fire()
    assert cloak.calls == [(HWND, True), (HWND, False)]
    assert caplog.records[-1].getMessage().startswith("Window: shown after the limit (")
    window.frameSwapped.emit()
    _deliver()
    assert cloak.calls == [(HWND, True), (HWND, False)]


def test_a_graphics_error_shows_the_window(covered):
    window, cloak, _made, timer = covered
    window.sceneGraphError.emit(QQuickWindow.SceneGraphError.ContextNotAvailable,
                                "Failed to initialize graphics backend.")
    _deliver()
    assert cloak.calls == [(HWND, True), (HWND, False)]
    assert not timer.active


def test_a_hidden_window_is_uncloaked_and_other_states_wait(covered):
    window, cloak, _made, timer = covered
    window.show_as(_V.Maximized)
    window.show_as(_V.Minimized)
    assert cloak.calls == [(HWND, True)]
    assert timer.active
    window.show_as(_V.Hidden)
    assert cloak.calls == [(HWND, True), (HWND, False)]
    assert not timer.active


@pytest.mark.parametrize("answer", [False, OSError("no compositor")])
def test_a_cloak_that_fails_leaves_the_window_as_it_was(qapp, caplog, answer):
    window, cloak = Window(), Cloak(answer)
    with caplog.at_level(logging.INFO, logger="memanga.gui.quick"):
        assert _cover(window, cloak) is None
    assert len(caplog.records) == 1
    assert caplog.records[0].levelno == logging.INFO
    assert caplog.records[0].getMessage().startswith("Window: not hidden until its first frame")
    assert _receivers(window) == window.baseline
    window.frameSwapped.emit()
    window.show_as(_V.Hidden)
    _deliver()
    assert cloak.calls == [(HWND, True)]
    assert window.updates == 0


@pytest.mark.parametrize("failure", [False, OSError("busy")])
def test_an_uncloak_that_fails_is_tried_once_more(qapp, caplog, failure):
    window, cloak = Window(), Cloak(True, failure, True)
    made = cover("win32", window, cloak=cloak, timer=Timer)
    timer = made._timer
    with caplog.at_level(logging.INFO, logger="memanga.gui.quick"):
        window.frameSwapped.emit()
        _deliver()
        assert cloak.calls == [(HWND, True), (HWND, False)]
        assert (timer.active, timer.ms) == (True, first_frame.RETRY_MS)
        timer.fire()
    assert cloak.calls == [(HWND, True), (HWND, False), (HWND, False)]
    assert not timer.active
    assert [record.levelno for record in caplog.records] == [logging.WARNING, logging.INFO]


def test_an_uncloak_that_fails_twice_is_left_and_logged(qapp, caplog):
    window, cloak = Window(), Cloak(True, False, False)
    made = cover("win32", window, cloak=cloak, timer=Timer)
    timer = made._timer
    with caplog.at_level(logging.INFO, logger="memanga.gui.quick"):
        timer.fire()
        timer.fire()
    assert cloak.calls == [(HWND, True), (HWND, False), (HWND, False)]
    assert not timer.active
    assert [record.levelno for record in caplog.records] == [logging.WARNING, logging.ERROR]


def test_without_the_system_s_cloak_the_window_shows_as_before(qapp, monkeypatch, caplog):
    def missing():
        raise AttributeError("module 'ctypes' has no attribute 'WinDLL'")

    monkeypatch.setattr(first_frame, "_set_window_attribute", missing)
    window = Window()
    with caplog.at_level(logging.INFO, logger="memanga.gui.quick"):
        assert _cover(window, None) is None
    assert "WinDLL" in caplog.records[0].getMessage()
    assert _receivers(window) == window.baseline


@pytest.mark.parametrize("on, value", [(True, 1), (False, 0)])
@pytest.mark.parametrize("result, accepted", [(0, True), (-2147024809, False)])
def test_the_system_s_cloak_sets_the_cloak_attribute(monkeypatch, on, value, result, accepted):
    calls = []

    def set_attribute(hwnd, attribute, pointer, size):
        calls.append((hwnd, attribute, pointer._obj.value, size))
        return result

    monkeypatch.setattr(first_frame, "_set_window_attribute", lambda: set_attribute)
    assert first_frame.dwm_cloak(HWND, on) is accepted
    assert calls == [(HWND, 13, value, ctypes.sizeof(ctypes.c_int))]


def test_the_run_hides_the_window_before_the_draw_watch_and_the_chrome():
    source = inspect.getsource(launch._run)
    covered = source.index("first_frame.cover(sys.platform, roots[0])")
    assert source.index("if not roots:") < covered
    assert covered < source.index("draw_watch = DrawWatch(")
    assert covered < source.index("services.chrome.attach(roots[0])")
    # The self-test keeps its own wait for a frame (``_wait_first_frame``)
    # and hides nothing.
    assert "first_frame.cover" not in inspect.getsource(launch.verify)
