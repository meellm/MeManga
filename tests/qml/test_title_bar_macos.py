"""The bars under macOS's own traffic lights (S47) at 1100 x 750: the
brand starts at x 94 and "Add manga" ends 22 px from the right edge;
the reader's first control starts at x 82 and its last ends 22 px from
the right; no window buttons, borders or edge line are drawn; a drag on
the bar, also beside the lights, moves the window and a double click
zooms it; with the insets at 0 (fullscreen) the bars are as with the
system frame. A stand-in chrome with the macOS values."""

from __future__ import annotations

import pytest

from .reader_fakes import Readers
from .test_library_shelf import _activate, _laid_out, _scene
from .test_reader_strip import _open
from .test_title_bar_chrome import _drag, _gap_after_brand, _right
from .test_window_buttons import FakeChrome


class MacFake(FakeChrome):
    """Custom mode with the macOS insets: not frameless, no buttons of
    its own, the lights on the left."""

    def _get_frameless(self):
        return False

    def _get_left_inset(self):
        return self._bar(74)

    def _get_right_inset(self):
        return self._bar(2)

    def _get_reader_left_inset(self):
        return self._bar(68)

    def _get_reader_right_inset(self):
        return self._bar(8)

    def _get_show_window_buttons(self):
        return False

    def _get_button_side(self):
        return "left"


@pytest.fixture
def mac(quick_services):
    """The stand-in chrome with the macOS values, before the window is
    made."""
    quick_services.chrome = MacFake(custom=True)
    return quick_services.chrome


@pytest.fixture
def make_view(quick_services, tmp_path, monkeypatch):
    readers = Readers(quick_services, tmp_path, monkeypatch)
    yield readers.make
    readers.close()


# S47 12
def test_the_app_bar_clears_the_lights(mac, quick_window, find, assert_quiet):
    from PySide6.QtCore import Qt

    window = quick_window.window
    _laid_out(quick_window)
    width = window.width()
    assert not window.flags() & Qt.WindowType.FramelessWindowHint
    assert _scene(find(window, "brand")).x() == pytest.approx(94, abs=1)
    assert width - _right(find(window, "addButton")) == pytest.approx(22, abs=1)
    assert find(window, "windowButtons").property("visible") is False
    assert find(window, "resizeBorders").property("visible") is False
    assert find(window, "windowEdge").property("visible") is False
    assert find(window, "titleDrag").property("enabled") is True
    assert_quiet(quick_window)


# S47 13
def test_the_reader_bar_clears_the_lights(qtbot, mac, make_view, quick_window, find,
                                          named_items, assert_quiet):
    make_view("continuous")
    page, _strip = _open(qtbot, quick_window, find)
    bar = find(page, "readerTopBar")
    _laid_out(quick_window)
    width = quick_window.window.width()
    assert _scene(find(page, "readerBack")).x() == pytest.approx(82, abs=1)
    assert width - _right(find(page, "readerFullscreen")) == pytest.approx(22, abs=1)
    (buttons,) = named_items(bar, "windowButtons")
    assert buttons.property("visible") is False
    (drag,) = named_items(bar, "readerDrag")
    assert drag.property("enabled") is True
    assert_quiet(quick_window)


# S47 14
def test_a_drag_beside_the_lights_moves_and_a_double_click_zooms(qtbot, mac, quick_window,
                                                                 find, assert_quiet):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    window = quick_window.window
    _activate(qtbot, quick_window)
    _laid_out(quick_window)
    _drag(window, QPoint(40, 27), 6)
    assert mac.calls == ["move"]
    mac.calls.clear()
    _drag(window, _gap_after_brand(find, window), 6)
    assert mac.calls == ["move"]
    mac.calls.clear()
    QTest.mouseDClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                      QPoint(40, 27))
    assert mac.calls == ["toggleMaximize"]
    assert_quiet(quick_window)


# S47 15
def test_with_the_insets_at_zero_the_bars_are_as_with_the_system_frame(qtbot, mac, make_view,
                                                                       quick_window, find,
                                                                       assert_quiet):
    window = quick_window.window
    _laid_out(quick_window)
    width = window.width()
    brand = find(window, "brand")
    mac.set_states(fullscreen=True)
    qtbot.waitUntil(lambda: abs(_scene(brand).x() - 20) <= 1, timeout=2000)
    assert width - _right(find(window, "addButton")) == pytest.approx(20, abs=1)
    assert find(window, "titleDrag").property("enabled") is False
    make_view("continuous")
    page, _strip = _open(qtbot, quick_window, find)
    _laid_out(quick_window)
    assert _scene(find(page, "readerBack")).x() == pytest.approx(14, abs=1)
    assert width - _right(find(page, "readerFullscreen")) == pytest.approx(14, abs=1)
    assert_quiet(quick_window)
