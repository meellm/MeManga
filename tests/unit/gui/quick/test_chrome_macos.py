"""MeManga's own title bar on macOS (S47), without macOS: a fake
Objective-C runtime with a scripted NSWindow. Install's three settings
in order and the toolbar; a window without the toolbar calls; a null
window; a failure after the settings restores them; the insets; the
settings applied again after a state change; opt-in."""

from __future__ import annotations

import ctypes

import pytest
from PySide6.QtCore import Qt

from memanga.gui.quick.platform import chrome_macos as cm
from memanga.gui.quick.platform import chrome_select as cs

from .test_chrome_native import FakeWindow
from .test_chrome_select import AppSettings, Config

VIEW = 0xA000
NS_WINDOW = 0xA100
TOOLBAR_CLASS = 0xB000
TOOLBAR = 0xB100
STRING_CLASS = 0xC000
IDENTIFIER = 0xC100
MASK = 0b1111  # titled, closable, miniaturizable, resizable

_STATE = Qt.WindowState


class FakeRuntime:
    """The runtime of ``objc``: messages are recorded in ``calls`` as
    ``(receiver, selector, args)``; the window keeps its three values;
    ``fail``: selectors that raise; ``responding``: True or the
    selectors the objects answer."""

    def __init__(self, ns_window=NS_WINDOW, fail=(), responding=True):
        self.ns_window = ns_window
        self.fail = set(fail)
        self.responding = responding
        self.values = {"styleMask": MASK, "titleVisibility": 0,
                       "titlebarAppearsTransparent": False}
        self.calls = []

    def cls(self, name):
        classes = {"NSToolbar": TOOLBAR_CLASS, "NSString": STRING_CLASS}
        if name not in classes:
            raise LookupError(name)
        return classes[name]

    def responds(self, obj, selector):
        return bool(obj) and (self.responding is True or selector in self.responding)

    def send(self, obj, selector, *args, restype=ctypes.c_void_p, argtypes=()):
        if not obj:
            raise ValueError(selector)
        assert len(args) == len(tuple(argtypes)), selector
        self.calls.append((obj, selector, args))
        if selector in self.fail:
            raise OSError(selector)
        if obj == VIEW and selector == "window":
            return self.ns_window
        if obj == NS_WINDOW:
            if selector in self.values:
                return self.values[selector]
            setters = {"setStyleMask:": "styleMask", "setTitleVisibility:": "titleVisibility",
                       "setTitlebarAppearsTransparent:": "titlebarAppearsTransparent"}
            if selector in setters:
                self.values[setters[selector]] = args[0]
            return None
        if (obj, selector) in ((TOOLBAR_CLASS, "alloc"), (TOOLBAR, "initWithIdentifier:")):
            return TOOLBAR
        if (obj, selector) == (STRING_CLASS, "stringWithUTF8String:"):
            return IDENTIFIER
        return None

    def window_calls(self):
        return [(selector, args) for obj, selector, args in self.calls
                if obj == NS_WINDOW and selector.startswith("set")]


class ViewWindow(FakeWindow):
    def winId(self):  # noqa: N802 (QWindow's name)
        return VIEW


class Later:
    def __init__(self):
        self.waiting = []

    def __call__(self, function):
        self.waiting.append(function)

    def run(self):
        waiting, self.waiting = self.waiting, []
        for function in waiting:
            function()


def _made(runtime):
    later = Later()
    chrome = cm.MacChrome(load=lambda: runtime, later=later)
    window = ViewWindow()
    failed = []
    chrome.failed.connect(failed.append)
    chrome.attach(window)
    return chrome, window, later, failed


# S47 5
def test_install_sets_the_three_values_in_order_and_attaches_the_toolbar():
    runtime = FakeRuntime()
    chrome, *_rest, failed = _made(runtime)
    assert failed == []
    assert runtime.window_calls() == [
        ("setStyleMask:", (MASK | (1 << 15),)),
        ("setTitlebarAppearsTransparent:", (True,)),
        ("setTitleVisibility:", (1,)),
        ("setToolbar:", (TOOLBAR,)),
        ("setToolbarStyle:", (3,)),
    ]
    sent = [(obj, selector, args) for obj, selector, args in runtime.calls]
    assert (STRING_CLASS, "stringWithUTF8String:", (b"MeMangaTitleBar",)) in sent
    assert (TOOLBAR, "initWithIdentifier:", (IDENTIFIER,)) in sent
    assert (TOOLBAR, "setShowsBaselineSeparator:", (False,)) in sent
    assert chrome.mode == "custom" and chrome.frameless is False


# S47 6
def test_without_the_toolbar_calls_the_three_values_still_apply():
    runtime = FakeRuntime(responding={"alloc", "stringWithUTF8String:"})
    chrome, *_rest, failed = _made(runtime)
    assert failed == []
    assert [selector for selector, _args in runtime.window_calls()] == [
        "setStyleMask:", "setTitlebarAppearsTransparent:", "setTitleVisibility:"]
    assert chrome.mode == "custom" and chrome.leftInset == 74


def test_before_macos_11_the_toolbar_has_no_style():
    runtime = FakeRuntime(responding={"alloc", "stringWithUTF8String:", "setToolbar:",
                                      "initWithIdentifier:"})
    _chrome, *_rest, failed = _made(runtime)
    assert failed == []
    assert [selector for selector, _args in runtime.window_calls()][-1] == "setToolbar:"


# S47 7
def test_a_null_window_changes_nothing_and_is_recorded():
    runtime = FakeRuntime(ns_window=None)
    settings, told = AppSettings(), []
    chrome = cm.MacChrome(load=lambda: runtime, later=Later())
    watch = cs.ChromeWatch(chrome, settings, told.append, parent=chrome)
    chrome.attach(ViewWindow())
    assert runtime.window_calls() == []
    assert settings.values == {cs.FAILED_KEY: "install"}
    assert len(told) == 1
    assert chrome.mode == "native"
    assert (chrome.leftInset, chrome.rightInset) == (0, 0)
    assert (chrome.readerLeftInset, chrome.readerRightInset) == (0, 0)
    assert watch is not None


def test_a_missing_runtime_is_an_install_failure():
    def missing():
        raise OSError("no runtime")

    chrome = cm.MacChrome(load=missing, later=Later())
    failed = []
    chrome.failed.connect(failed.append)
    chrome.attach(ViewWindow())
    assert failed == ["install"] and chrome.mode == "native"


# S47 8
@pytest.mark.parametrize("selector", ["setTitleVisibility:", "setTitlebarAppearsTransparent:"])
def test_a_failure_after_the_mask_restores_the_saved_values(selector):
    runtime = FakeRuntime(fail={selector})
    chrome, *_rest, failed = _made(runtime)
    assert failed == ["install"]
    assert chrome.mode == "native"
    assert runtime.values["styleMask"] == MASK
    assert runtime.values["titlebarAppearsTransparent"] is False
    assert runtime.values["titleVisibility"] == 0
    assert "setToolbar:" not in [name for name, _args in runtime.window_calls()]


# S47 9
def test_insets_windowed_and_in_fullscreen():
    chrome, window, _later, _failed = _made(FakeRuntime())
    assert (chrome.leftInset, chrome.rightInset) == (74, 2)
    assert (chrome.readerLeftInset, chrome.readerRightInset) == (68, 8)
    assert chrome.showWindowButtons is False and chrome.buttonSide == "left"
    assert chrome.systemCaption is False
    window.set_states(_STATE.WindowFullScreen)
    assert (chrome.leftInset, chrome.rightInset) == (0, 0)
    assert (chrome.readerLeftInset, chrome.readerRightInset) == (0, 0)
    window.set_states(_STATE.WindowNoState)
    assert chrome.leftInset == 74


# S47 10
def test_a_lost_setting_is_applied_again_after_a_state_change():
    runtime = FakeRuntime()
    _chrome, window, later, failed = _made(runtime)
    runtime.calls.clear()
    # Nothing lost: nothing set.
    window.set_states(_STATE.WindowMaximized)
    later.run()
    assert runtime.window_calls() == []
    # Qt rewrote the mask.
    runtime.values["styleMask"] = MASK
    window.set_states(_STATE.WindowNoState)
    later.run()
    assert [name for name, _args in runtime.window_calls()] == [
        "setStyleMask:", "setTitlebarAppearsTransparent:", "setTitleVisibility:"]
    assert runtime.values["styleMask"] & (1 << 15)
    # Not in fullscreen.
    runtime.calls.clear()
    window.set_states(_STATE.WindowFullScreen)
    runtime.values["titlebarAppearsTransparent"] = False
    later.run()
    assert runtime.window_calls() == []
    assert failed == []


def test_three_failed_reapplies_stop_and_report():
    runtime = FakeRuntime()
    _chrome, window, later, failed = _made(runtime)
    runtime.fail.add("styleMask")
    for states in (_STATE.WindowMaximized, _STATE.WindowNoState, _STATE.WindowMaximized):
        window.set_states(states)
        later.run()
    assert failed == ["reapply"]
    runtime.calls.clear()
    window.set_states(_STATE.WindowNoState)
    later.run()
    assert runtime.calls == []


# S47 11
def test_macos_stays_native_until_the_setting_is_turned_off():
    assert cs.decide("darwin", "cocoa", {}, None, False, False) == (cs.NATIVE, "default")
    assert cs.decide("darwin", "cocoa", {cs.ENV: "custom"}, None, False, False) == (
        cs.CUSTOM, "env")
    chrome = cs.make("darwin", "cocoa", {cs.ENV: "custom"}, Config(), AppSettings())
    assert isinstance(chrome, cm.MacChrome) and chrome.fallback == ""
    native = cs.make("darwin", "cocoa", {}, Config(), AppSettings())
    assert not isinstance(native, cm.MacChrome) and native.mode == "native"
    chosen = cs.make("darwin", "cocoa", {}, Config(native=False), AppSettings())
    assert isinstance(chosen, cm.MacChrome) and chosen.fallback == ""
