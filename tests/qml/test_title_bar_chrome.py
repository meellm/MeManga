"""The title bars with MeManga's own window chrome (S45) at 1100 x 750:
the native mode draws nothing new; in custom mode a drag on the bar's
empty part moves the window (not a small one, not one on a tab), a
double click maximises, each resize border asks for its edges and none
exists while maximised, and the reader's bar ends with the buttons and
keeps its controls clear of them (none in fullscreen). A stand-in
chrome records what is asked of it."""

from __future__ import annotations

import pytest

from .reader_fakes import Readers
from .test_library_shelf import _activate, _laid_out, _scene
from .test_reader_strip import _open
from .test_window_buttons import FakeChrome

TOP, LEFT, RIGHT, BOTTOM = 1, 2, 4, 8  # Qt.Edge
EDGES = {"top": TOP, "bottom": BOTTOM, "left": LEFT, "right": RIGHT,
         "topLeft": TOP | LEFT, "topRight": TOP | RIGHT,
         "bottomLeft": BOTTOM | LEFT, "bottomRight": BOTTOM | RIGHT}


@pytest.fixture
def custom(quick_services):
    """The stand-in chrome in custom mode, before the window is made."""
    quick_services.chrome = FakeChrome(custom=True)
    return quick_services.chrome


@pytest.fixture
def make_view(quick_services, tmp_path, monkeypatch):
    readers = Readers(quick_services, tmp_path, monkeypatch)
    yield readers.make
    readers.close()


def _right(item):
    return _scene(item).x() + item.property("width")


def _gap_after_brand(find, window):
    """A point on the title bar's empty part: between the wordmark and
    the tabs, mid-height."""
    from PySide6.QtCore import QPoint

    brand = find(window, "brand")
    return QPoint(round(_right(brand) + 11), 27)


def _drag(window, start, dx):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    left, none = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
    QTest.mousePress(window, left, none, start)
    for step in range(1, dx + 1):
        QTest.mouseMove(window, QPoint(start.x() + step, start.y()))
    QTest.mouseRelease(window, left, none, QPoint(start.x() + dx, start.y()))


# S45 8
def test_native_mode_draws_no_window_parts(quick_window, find, assert_quiet):
    from PySide6.QtCore import Qt

    window = quick_window.window
    _laid_out(quick_window)
    assert not window.flags() & Qt.WindowType.FramelessWindowHint
    assert find(window, "windowButtons").property("visible") is False
    assert find(window, "resizeBorders").property("visible") is False
    assert find(window, "windowEdge").property("visible") is False
    assert find(window, "titleDrag").property("enabled") is False
    add = find(window, "addButton")
    assert window.width() - _right(add) == pytest.approx(20, abs=1)
    assert_quiet(quick_window)


# S45 11
def test_a_drag_on_the_empty_bar_moves_the_window(qtbot, custom, quick_window, find,
                                                  assert_quiet):
    from PySide6.QtCore import QPoint

    window = quick_window.window
    _activate(qtbot, quick_window)
    _laid_out(quick_window)
    start = _gap_after_brand(find, window)
    tabs = find(window, "tabBar")
    assert start.x() < _scene(tabs).x()
    _drag(window, start, 6)
    assert custom.calls == ["move"]
    custom.calls.clear()
    _drag(window, start, 2)
    assert custom.calls == []
    tab = find(window, "tab")
    centre = _scene(tab, tab.property("width") / 2, tab.property("height") / 2).toPoint()
    _drag(window, QPoint(centre.x() - 3, centre.y()), 6)
    assert "move" not in custom.calls
    assert_quiet(quick_window)


# S45 12
def test_a_double_click_on_the_empty_bar_maximises(qtbot, custom, quick_window, find,
                                                   assert_quiet):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    window = quick_window.window
    _activate(qtbot, quick_window)
    _laid_out(quick_window)
    QTest.mouseDClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                      _gap_after_brand(find, window))
    assert custom.calls == ["toggleMaximize"]
    assert_quiet(quick_window)


# S45 13
def test_each_resize_border_asks_for_its_edges(qtbot, custom, quick_window, find,
                                               assert_quiet):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    window = quick_window.window
    _activate(qtbot, quick_window)
    _laid_out(quick_window)
    width, height = window.width(), window.height()
    left, none = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
    for name, edges in EDGES.items():
        area = find(window, f"resize_{name}")
        size = (area.property("width"), area.property("height"))
        if name in ("top", "bottom"):
            assert size == pytest.approx((width - 24, 6), abs=1), name
        elif name in ("left", "right"):
            assert size == pytest.approx((6, height - 24), abs=1), name
        else:
            assert size == (12, 12), name
        centre = _scene(area, size[0] / 2, size[1] / 2).toPoint()
        custom.calls.clear()
        QTest.mousePress(window, left, none, centre)
        QTest.mouseRelease(window, left, none, centre)
        assert custom.calls == [("resize", edges)], name
    custom.set_states(maximized=True)
    borders = find(window, "resizeBorders")
    qtbot.waitUntil(lambda: borders.property("visible") is False, timeout=2000)
    assert find(window, "windowEdge").property("visible") is False
    custom.calls.clear()
    QTest.mousePress(window, left, none, _scene(find(window, "resize_topLeft"), 6, 6).toPoint())
    QTest.mouseRelease(window, left, none, _scene(find(window, "resize_topLeft"), 6, 6).toPoint())
    assert ("resize", TOP | LEFT) not in custom.calls
    assert_quiet(quick_window)


# S45 15
def test_the_reader_bar_ends_with_the_buttons(qtbot, custom, make_view, quick_window, find,
                                              named_items, assert_quiet):
    make_view("continuous")
    page, _strip = _open(qtbot, quick_window, find)
    bar = find(page, "readerTopBar")
    (buttons,) = named_items(bar, "windowButtons")
    _laid_out(quick_window)
    width = quick_window.window.width()
    assert buttons.property("visible") is True
    assert (_scene(buttons).x(), _scene(buttons).y()) == pytest.approx((width - 132, 0), abs=1)
    fullscreen = find(page, "readerFullscreen")
    assert _right(fullscreen) == pytest.approx(width - 132 - 14, abs=1)
    assert _scene(find(page, "readerBack")).x() == pytest.approx(14, abs=1)
    (drag,) = named_items(bar, "readerDrag")
    assert drag.property("enabled") is True
    custom.set_states(fullscreen=True)
    qtbot.waitUntil(lambda: buttons.property("visible") is False, timeout=2000)
    _laid_out(quick_window)
    assert _right(fullscreen) == pytest.approx(width - 14, abs=1)
    assert drag.property("enabled") is False
    assert_quiet(quick_window)
