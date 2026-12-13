"""MeManga's own title bar on Linux (S45): frameless, custom mode, the
window buttons and their insets while windowed, none in fullscreen; the
backend is found by its path. A fake window, no QML engine."""

from __future__ import annotations

from PySide6.QtCore import Qt

from memanga.gui.quick.platform import chrome_select as cs
from memanga.gui.quick.platform.chrome_linux import LinuxChrome

from .test_chrome_native import FakeWindow
from .test_chrome_select import AppSettings, Config

_STATE = Qt.WindowState


# S45 5
def test_linux_chrome_is_frameless_with_buttons_and_insets_while_windowed():
    chrome = LinuxChrome()
    assert chrome.mode == "custom"
    assert chrome.frameless is True
    assert chrome.showWindowButtons is True
    assert (chrome.leftInset, chrome.rightInset) == (0, 134)
    assert (chrome.readerLeftInset, chrome.readerRightInset) == (0, 132)
    assert chrome.buttonSide == "right"


def test_fullscreen_has_no_buttons_and_no_insets():
    chrome, window = LinuxChrome(), FakeWindow()
    chrome.attach(window)
    seen = []
    chrome.changed.connect(lambda: seen.append(True))
    window.set_states(_STATE.WindowFullScreen)
    assert seen == [True]
    assert chrome.showWindowButtons is False
    assert (chrome.leftInset, chrome.rightInset) == (0, 0)
    assert (chrome.readerLeftInset, chrome.readerRightInset) == (0, 0)
    assert chrome.frameless is True
    window.set_states(_STATE.WindowMaximized)
    assert chrome.showWindowButtons is True and chrome.rightInset == 134
    assert chrome.maximized is True


def test_make_loads_the_linux_backend_by_its_path():
    settings = AppSettings()
    chrome = cs.make("linux", "wayland", {cs.ENV: "custom"}, Config(), settings)
    assert isinstance(chrome, LinuxChrome) and chrome.fallback == ""
    assert cs.is_starting(settings) is True
    # The default on X11 only: Wayland keeps the system frame until the
    # setting is turned off.
    default = cs.make("linux", "xcb", {}, Config(), AppSettings())
    assert isinstance(default, LinuxChrome)
    native = cs.make("linux", "wayland", {}, Config(), AppSettings())
    assert not isinstance(native, LinuxChrome) and native.mode == "native"
    chosen = cs.make("linux", "wayland", {}, Config(native=False), AppSettings())
    assert isinstance(chosen, LinuxChrome)
