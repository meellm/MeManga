"""MeManga's own title bar on Windows (S46), without Windows: a fake
``user32`` and real ``MSG`` structures in memory handed to the filter as
the binding hands them (an event type and an address). The module
imports everywhere; an install that fails leaves the system title bar;
only this window's messages are answered; the maximise button's hover,
press and click; three errors give the title bar back. On the Windows
runner the real ``user32`` functions and structures are checked too."""

from __future__ import annotations

import ctypes
import sys

import pytest
from PySide6.QtCore import QByteArray, Qt

from memanga.gui.quick.platform import chrome_select as cs
from memanga.gui.quick.platform import chrome_windows as cw
from memanga.gui.quick.platform import hit_test as ht

from .test_chrome_native import FakeWindow
from .test_chrome_select import AppSettings, Config

HWND = 0x5A5A0
OTHER = 0x6B6B0
GENERIC = b"windows_generic_MSG"


class FakeUser32:
    """The backend's ``user32`` calls, recorded; the window rectangle,
    DPI and maximised state are set by the test. ``broken``: the names
    of the calls that raise OSError."""

    def __init__(self, rect=(200, 100, 1300, 850), dpi=96, zoomed=False, broken=()):
        self.rect = rect
        self.dpi_value = dpi
        self.zoomed = zoomed
        self.broken = set(broken)
        self.calls = []

    def _call(self, name, *args):
        self.calls.append((name, *args))
        if name in self.broken:
            raise OSError(5, f"{name} failed")

    def window_rect(self, hwnd):
        self._call("window_rect", hwnd)
        return self.rect

    def frame_changed(self, hwnd):
        self._call("frame_changed", hwnd)

    def dpi(self, hwnd):
        self._call("dpi", hwnd)
        return self.dpi_value

    def metric(self, index, dpi):
        self._call("metric", index, dpi)
        # 4 + 4 and a 23 px caption at 96 DPI, as Windows 10 and 11 give.
        return {cw.SM_CXSIZEFRAME: 4, cw.SM_CYSIZEFRAME: 4,
                cw.SM_CXPADDEDBORDER: 4, cw.SM_CYCAPTION: 23}[index] * dpi // 96

    def is_zoomed(self, hwnd):
        self._call("is_zoomed", hwnd)
        return self.zoomed

    def track_leave(self, hwnd):
        self._call("track_leave", hwnd)


class HwndWindow(FakeWindow):
    def winId(self):  # noqa: N802 (QWindow's name)
        return HWND


class Later:
    """Runs what the chrome defers when the test says so."""

    def __init__(self):
        self.waiting = []

    def __call__(self, function):
        self.waiting.append(function)

    def run(self):
        waiting, self.waiting = self.waiting, []
        for function in waiting:
            function()


@pytest.fixture
def made(qapp):
    """An installed chrome over a fake window with the fake ``user32``."""
    user32, later = FakeUser32(), Later()
    chrome = cw.WindowsChrome(user32=user32, later=later)
    window = HwndWindow()
    failed = []
    chrome.failed.connect(failed.append)
    chrome.attach(window)
    yield chrome, window, user32, later, failed
    chrome.release()


def _send(chrome, message, wparam=0, lparam=0, *, hwnd=HWND, event_type=GENERIC):
    msg = cw.MSG(hwnd, message, wparam, lparam, 0, 0, 0)
    return chrome.on_native(event_type, ctypes.addressof(msg))


def _lparam(x, y):
    return ((y & 0xFFFF) << 16) | (x & 0xFFFF)


def _hit(chrome, x, y, **kw):
    return _send(chrome, cw.WM_NCHITTEST, 0, _lparam(x, y), **kw)


def _bar(chrome):
    # As QML reports it: [x, y, width, height] in logical pixels.
    chrome.setBar(54.0, [[968.0, 0.0, 44.0, 54.0], [1056.0, 0.0, 44.0, 54.0],
                         [300.0, 12.0, 100.0, 30.0]], [1012.0, 0.0, 44.0, 54.0])


# S46 6
def test_the_module_imports_and_its_structures_have_the_windows_layout():
    pointer = ctypes.sizeof(ctypes.c_void_p)
    assert ctypes.sizeof(cw.RECT) == 16
    assert cw.MSG.message.offset == pointer
    assert cw.MSG.lParam.offset == 3 * pointer
    assert cw.MSG.pt_x.offset == 4 * pointer + 4
    assert cw.TRACKMOUSEEVENT.hwndTrack.offset == 8
    chrome = cw.WindowsChrome()
    assert chrome.mode == "custom" and chrome.frameless is False
    assert chrome.systemCaption is True and chrome.showWindowButtons is True
    assert (chrome.rightInset, chrome.readerRightInset) == (134, 132)
    assert (chrome.leftInset, chrome.readerLeftInset) == (0, 0)


def test_install_installs_the_filter_and_asks_for_the_frame_again(made):
    chrome, _window, user32, _later, failed = made
    assert failed == []
    assert ("frame_changed", HWND) in user32.calls
    assert chrome.mode == "custom" and chrome.systemCaption is True


# S46 7
def test_an_install_that_raises_leaves_the_system_title_bar(qapp):
    user32 = FakeUser32(broken={"frame_changed"})
    chrome = cw.WindowsChrome(user32=user32, later=Later())
    failed = []
    chrome.failed.connect(failed.append)
    chrome.attach(HwndWindow())
    try:
        assert failed == ["install"]
        assert chrome._filter_app is None
        assert chrome.mode == "native"
        assert chrome.systemCaption is False and chrome.showWindowButtons is False
        assert (chrome.rightInset, chrome.readerRightInset) == (0, 0)
        assert _hit(chrome, 700, 130) == cw.NOT_HANDLED
    finally:
        chrome.release()


@pytest.mark.skipif(sys.platform == "win32", reason="user32 exists on Windows")
def test_without_user32_the_install_fails_and_the_title_bar_stays(qapp):
    chrome = cw.WindowsChrome(later=Later())
    failed = []
    chrome.failed.connect(failed.append)
    chrome.attach(HwndWindow())
    try:
        assert failed == ["install"]
        assert chrome.mode == "native" and chrome.systemCaption is False
    finally:
        chrome.release()


# S46 8
def test_only_this_window_s_messages_are_answered(made):
    chrome, *_ = made
    _bar(chrome)
    assert _hit(chrome, 700, 130) == (True, ht.HTCAPTION)
    assert _hit(chrome, 700, 130, hwnd=OTHER) == cw.NOT_HANDLED
    assert _hit(chrome, 700, 130, event_type=b"xcb_generic_event_t") == cw.NOT_HANDLED
    # The binding hands the event type as a QByteArray.
    assert _hit(chrome, 700, 130, event_type=QByteArray(GENERIC)) == (True, ht.HTCAPTION)
    assert _send(chrome, 0x0200, 0, _lparam(700, 130)) == cw.NOT_HANDLED  # WM_MOUSEMOVE


def test_the_hit_test_follows_the_bar_and_the_scale(made):
    chrome, _window, user32, *_ = made
    _bar(chrome)
    assert _hit(chrome, 1230, 130) == (True, ht.HTMAXBUTTON)
    assert _hit(chrome, 1180, 130) == (True, ht.HTCLIENT)
    assert _hit(chrome, 550, 130) == (True, ht.HTCLIENT)
    assert _hit(chrome, 200, 475) == (True, ht.HTLEFT)
    assert _hit(chrome, 700, 154) == (True, ht.HTCLIENT)
    assert _hit(chrome, 100, 130) == cw.NOT_HANDLED
    # At 150 % the logical bar is scaled by the window's DPI.
    user32.dpi_value, user32.rect = 144, (200, 100, 1850, 1225)
    assert _hit(chrome, 200 + 1530, 100 + 60) == (True, ht.HTMAXBUTTON)
    assert _hit(chrome, 200 + 11, 600) == (True, ht.HTLEFT)
    assert _hit(chrome, 200 + 12, 600) == (True, ht.HTCLIENT)


def test_maximised_the_client_area_is_inset_by_the_frame(made):
    chrome, window, user32, *_ = made
    _bar(chrome)
    user32.zoomed, user32.rect = True, (-8, -8, 1928, 1048)
    assert _hit(chrome, 0, 30) == (True, ht.HTCAPTION)  # no resize border
    assert _hit(chrome, 1012 + 20, 20) == (True, ht.HTMAXBUTTON)
    proposed = cw.RECT(-8, -8, 1928, 1048)
    answer = _send(chrome, cw.WM_NCCALCSIZE, 1, ctypes.addressof(proposed))
    assert answer == (True, 0)
    assert (proposed.left, proposed.top, proposed.right, proposed.bottom) == (0, 0, 1920, 1040)
    # Not maximised: the whole window, the rectangle left as it is.
    user32.zoomed = False
    proposed = cw.RECT(200, 100, 1300, 850)
    assert _send(chrome, cw.WM_NCCALCSIZE, 1, ctypes.addressof(proposed)) == (True, 0)
    assert (proposed.left, proposed.top, proposed.right, proposed.bottom) == (200, 100, 1300, 850)
    # wParam false and fullscreen are the system's.
    assert _send(chrome, cw.WM_NCCALCSIZE, 0, ctypes.addressof(proposed)) == cw.NOT_HANDLED
    window.set_states(Qt.WindowState.WindowFullScreen)
    assert _send(chrome, cw.WM_NCCALCSIZE, 1, ctypes.addressof(proposed)) == cw.NOT_HANDLED
    assert _hit(chrome, 700, 130) == cw.NOT_HANDLED
    assert chrome.showWindowButtons is False and chrome.rightInset == 0


# S46 9
def test_the_maximise_button_hovers_presses_and_toggles_once(made):
    chrome, window, user32, later, _failed = made
    seen = []
    chrome.changed.connect(lambda: seen.append((chrome.maxHovered, chrome.maxPressed)))
    assert _send(chrome, cw.WM_NCMOUSEMOVE, ht.HTMAXBUTTON) == cw.NOT_HANDLED
    assert chrome.maxHovered is True and ("track_leave", HWND) in user32.calls
    assert _send(chrome, cw.WM_NCMOUSELEAVE) == cw.NOT_HANDLED
    assert chrome.maxHovered is False
    # Down then up: one toggle, after the message.
    assert _send(chrome, cw.WM_NCLBUTTONDOWN, ht.HTMAXBUTTON) == (True, 0)
    assert chrome.maxPressed is True
    assert _send(chrome, cw.WM_NCLBUTTONUP, ht.HTMAXBUTTON) == (True, 0)
    assert chrome.maxPressed is False and window.calls == []
    later.run()
    assert window.calls == ["showMaximized"]
    # Down then leave: no toggle.
    _send(chrome, cw.WM_NCLBUTTONDOWN, ht.HTMAXBUTTON)
    _send(chrome, cw.WM_NCMOUSELEAVE)
    assert _send(chrome, cw.WM_NCLBUTTONUP, ht.HTMAXBUTTON) == (True, 0)
    later.run()
    assert window.calls == ["showMaximized"]
    # A move over the caption clears the hover; a press there is the
    # system's.
    _send(chrome, cw.WM_NCMOUSEMOVE, ht.HTMAXBUTTON)
    _send(chrome, cw.WM_NCMOUSEMOVE, ht.HTCAPTION)
    assert chrome.maxHovered is False
    assert _send(chrome, cw.WM_NCLBUTTONDOWN, ht.HTCAPTION) == cw.NOT_HANDLED
    assert _send(chrome, cw.WM_NCLBUTTONUP, ht.HTCAPTION) == cw.NOT_HANDLED
    # The second click of a double click counts as a press.
    assert _send(chrome, cw.WM_NCLBUTTONDBLCLK, ht.HTMAXBUTTON) == (True, 0)
    _send(chrome, cw.WM_NCLBUTTONUP, ht.HTMAXBUTTON)
    later.run()
    assert window.calls == ["showMaximized", "showNormal"]
    assert (True, False) in seen and (True, True) in seen


# S46 10
def test_three_errors_give_the_title_bar_back_and_report_filter(made):
    chrome, _window, user32, later, failed = made
    user32.broken.add("window_rect")
    before = user32.calls.count(("frame_changed", HWND))
    for _ in range(3):
        assert _hit(chrome, 700, 130) == cw.NOT_HANDLED
    assert failed == []
    later.run()
    assert failed == ["filter"]
    assert chrome._filter_app is None
    assert user32.calls.count(("frame_changed", HWND)) == before + 1
    assert chrome.mode == "native" and chrome.systemCaption is False
    assert chrome.showWindowButtons is False
    user32.broken.clear()
    assert _hit(chrome, 700, 130) == cw.NOT_HANDLED


def test_release_stops_answering(made):
    chrome, *_ = made
    _bar(chrome)
    chrome.release()
    assert chrome._filter_app is None
    assert _hit(chrome, 700, 130) == cw.NOT_HANDLED
    chrome.release()


# S97: made at 1100 x 750 the window becomes 1116 x 789 here; asked for
# as it is, it would grow by the frame at every start.
@pytest.mark.parametrize("dpi", [96, 192])
def test_the_rect_to_ask_for_is_without_the_system_frame(made, dpi):
    chrome, _window, user32, *_rest = made
    user32.dpi_value = dpi
    assert chrome.asked_rect((192, 69, 1116, 789)) == (200, 100, 1100, 750)


def test_with_the_system_title_bar_the_rect_to_ask_for_is_the_window_s(qapp):
    chrome = cw.WindowsChrome(user32=FakeUser32(broken={"frame_changed"}))
    chrome.attach(HwndWindow())
    assert chrome.mode == "native"
    assert chrome.asked_rect((200, 100, 1100, 750)) == (200, 100, 1100, 750)


def test_bar_values_from_qml_are_checked():
    chrome = cw.WindowsChrome(user32=FakeUser32(), later=Later())
    chrome.setBar(54.0, [[1, 2, 3, 4], [1, 2, 0, 4], ["x"], [1, 2, 3]], [])
    assert chrome._exclusions == [(1.0, 2.0, 4.0, 6.0)]
    assert chrome._max_button is None and chrome._bar_height == 54.0


# S46 11
def test_windows_stays_native_until_the_setting_is_turned_off():
    assert cs.decide("win32", "windows", {}, None, False, False) == (cs.NATIVE, "default")
    assert cs.decide("win32", "windows", {cs.ENV: "custom"}, None, False, False) == (
        cs.CUSTOM, "env")
    chrome = cs.make("win32", "windows", {cs.ENV: "custom"}, Config(), AppSettings())
    assert isinstance(chrome, cw.WindowsChrome) and chrome.fallback == ""
    native = cs.make("win32", "windows", {}, Config(), AppSettings())
    assert not isinstance(native, cw.WindowsChrome) and native.mode == "native"
    chosen = cs.make("win32", "windows", {}, Config(native=False), AppSettings())
    assert isinstance(chosen, cw.WindowsChrome) and chosen.fallback == ""


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_the_real_user32_functions_and_structures():
    from ctypes import wintypes

    user32 = cw.User32()
    assert ctypes.sizeof(cw.MSG) == ctypes.sizeof(wintypes.MSG)
    assert ctypes.sizeof(cw.RECT) == ctypes.sizeof(wintypes.RECT)
    assert cw.MSG.lParam.offset == wintypes.MSG.lParam.offset
    assert cw.MSG.pt_x.offset == wintypes.MSG.pt.offset
    assert user32.metric(cw.SM_CXPADDEDBORDER, 96) >= 0
