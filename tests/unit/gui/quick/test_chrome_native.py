"""The native window-chrome tier: the system frame stays, so QML draws no
window buttons and reserves no space. No window, no QML engine."""

from __future__ import annotations

from memanga.gui.quick.platform.chrome import WindowChrome


def test_native_mode_draws_no_buttons_and_no_insets():
    chrome = WindowChrome()
    assert chrome.mode == "native"
    assert chrome.leftInset == 0
    assert chrome.rightInset == 0
    assert chrome.showWindowButtons is False
    assert chrome.maximized is False
    assert chrome.fullscreen is False


def test_slots_do_nothing_without_a_window():
    chrome = WindowChrome()
    seen = []
    chrome.changed.connect(lambda: seen.append(True))
    chrome.minimize()
    chrome.toggleMaximize()
    chrome.close()
    chrome.startMove()
    chrome.startResize(1)
    assert seen == []
    assert chrome.maximized is False
