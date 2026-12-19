"""The reader's keys, wheel turns and click zones in the engine: a click
on a side third turns (following the reading direction), two fast
clicks turn twice, a drag pans and never turns, a wheel notch over a
fitting page turns, the cursor, the reading keys on a focused layout
button, and the fit keys on the View menu's rows."""

from __future__ import annotations

import pytest

from .reader_fakes import Readers
from .test_reader_strip import TITLE, _focused, _open
from .test_reader_view_menu import _row
from .test_reader_zoom import _wheel

BODY_TOP = 54  # the bar's height; no credit line
WIDTH = 1100


@pytest.fixture
def make_view(quick_services, tmp_path, monkeypatch):
    """make_view(mode): see ``reader_fakes.Readers``."""
    readers = Readers(quick_services, tmp_path, monkeypatch)
    yield readers.make
    readers.close()


def _active(qtbot, quick_window):
    window = quick_window.window
    window.requestActivate()
    qtbot.waitUntil(window.isActive, timeout=2000)
    return window


def _point(share, y=348):
    """A point of the window at ``share`` of the body's width."""
    from PySide6.QtCore import QPoint

    return QPoint(int(WIDTH * share), BODY_TOP + y)


def _click(window, point, double=False):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    click = QTest.mouseDClick if double else QTest.mouseClick
    click(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point)


def _press(window, key):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    QTest.keyClick(window, key, Qt.KeyboardModifier.NoModifier)


def _view(qtbot, vm, index):
    qtbot.waitUntil(lambda: vm.property("viewIndex") == index, timeout=2000)


# 7.2-1
def test_a_click_on_a_side_third_turns(qtbot, make_view, quick_window, find, assert_quiet):
    window = _active(qtbot, quick_window)
    vm = make_view("single").vm
    _open(qtbot, quick_window, find)
    assert vm.property("clickZones") is True
    vm.setOption("direction", "ltr")
    _click(window, _point(0.9))
    _view(qtbot, vm, 1)
    _click(window, _point(0.1))
    _view(qtbot, vm, 0)
    _click(window, _point(0.5))
    _click(window, _point(0.9))
    _view(qtbot, vm, 1)  # the centre did nothing
    vm.setOption("direction", "rtl")
    _click(window, _point(0.1))  # the left third is forward right to left
    _view(qtbot, vm, 2)
    _click(window, _point(0.9))
    _view(qtbot, vm, 1)
    assert_quiet(quick_window)


# 7.2-2
def test_two_fast_clicks_turn_two_views(qtbot, make_view, quick_window, find, assert_quiet):
    window = _active(qtbot, quick_window)
    vm = make_view("single").vm
    _open(qtbot, quick_window, find)
    vm.setOption("direction", "ltr")
    # On a window, mouseDClick is two press-release pairs at one time: a
    # double click, so two fast clicks.
    _click(window, _point(0.9), double=True)
    _view(qtbot, vm, 2)
    _click(window, _point(0.9))  # and a later single click: one more
    _view(qtbot, vm, 3)
    assert_quiet(quick_window)


# 7.2-3
def test_a_drag_pans_and_never_turns(qtbot, make_view, quick_window, find, assert_quiet):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    window = _active(qtbot, quick_window)
    vm = make_view("single").vm
    _page, strip = _open(qtbot, quick_window, find)
    vm.setOption("direction", "ltr")
    vm.setOption("fit", "width")
    qtbot.waitUntil(lambda: strip.property("contentHeight") > strip.property("height"),
                    timeout=2000)
    left, none = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
    QTest.mousePress(window, left, none, _point(0.9, 400))
    QTest.mouseMove(window, _point(0.9, 395))
    QTest.mouseMove(window, _point(0.9, 380))
    qtbot.waitUntil(lambda: strip.property("contentY") == pytest.approx(20, abs=1),
                    timeout=2000)
    QTest.mouseRelease(window, left, none, _point(0.9, 380))
    assert strip.property("contentY") == pytest.approx(20, abs=1)
    assert vm.property("viewIndex") == 0
    assert_quiet(quick_window)


# 7.2-4
def test_a_wheel_notch_turns_a_fitting_page_and_the_cursor(qtbot, make_view, quick_window,
                                                           find, assert_quiet):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    window = _active(qtbot, quick_window)
    reader = make_view("single")
    vm = reader.vm
    page, _strip = _open(qtbot, quick_window, find)
    pointer = find(page, "readerInput")
    assert pointer.property("cursorName") == "pointer"
    # The pointing hand over the side thirds only: the centre turns nothing.
    for share, shape in ((0.1, Qt.CursorShape.PointingHandCursor),
                         (0.5, Qt.CursorShape.ArrowCursor),
                         (0.9, Qt.CursorShape.PointingHandCursor)):
        QTest.mouseMove(window, _point(share))
        assert window.cursor().shape() == shape, share
    _wheel(window, 550, 400, -120)
    _view(qtbot, vm, 1)
    reader.config.reader_click_zones = False
    vm.setLayout("double")  # the values are read again
    qtbot.waitUntil(lambda: pointer.property("cursorName") == "arrow", timeout=2000)
    vm.setLayout("continuous")  # the strip overflows: the open hand
    qtbot.waitUntil(lambda: pointer.property("cursorName") == "open", timeout=2000)
    assert_quiet(quick_window)


# 7.2-5 (TestToolbarKeyboard::test_arrows_on_a_layout_button_read_and_change_nothing)
def test_arrows_on_a_layout_button_read_and_change_nothing(qtbot, make_view, quick_window,
                                                           find, assert_quiet):
    from PySide6.QtCore import Qt

    window = _active(qtbot, quick_window)
    reader = make_view("single")
    vm = reader.vm
    _open(qtbot, quick_window, find)
    qtbot.waitUntil(lambda: _focused(quick_window) == "readerKeys", timeout=2000)
    for _ in range(3):
        _press(window, Qt.Key.Key_Tab)
    assert _focused(quick_window) == "layout_single"
    entry = dict(reader.config.entry(TITLE))
    _press(window, Qt.Key.Key_Left)  # forward under right to left
    _view(qtbot, vm, 1)
    _press(window, Qt.Key.Key_PageDown)
    _view(qtbot, vm, 2)
    assert _focused(quick_window) == "layout_single"
    assert vm.property("layout") == "single"
    assert reader.config.entry(TITLE) == entry
    _press(window, Qt.Key.Key_Tab)
    _press(window, Qt.Key.Key_Space)  # Space still chooses the layout
    qtbot.waitUntil(lambda: vm.property("layout") == "double", timeout=2000)
    assert_quiet(quick_window)


# TestToolbarKeyboard::test_up_down_on_a_layout_button_scroll_the_strip
def test_up_down_on_a_layout_button_scroll_the_strip(qtbot, make_view, quick_window, find,
                                                     assert_quiet):
    from PySide6.QtCore import Qt

    window = _active(qtbot, quick_window)
    make_view("continuous")
    _page, strip = _open(qtbot, quick_window, find)
    qtbot.waitUntil(lambda: _focused(quick_window) == "readerKeys", timeout=2000)
    for _ in range(2):
        _press(window, Qt.Key.Key_Tab)
    assert _focused(quick_window) == "layout_continuous"
    _press(window, Qt.Key.Key_Down)  # half the view: 650 // 2
    qtbot.waitUntil(lambda: strip.property("contentY") == pytest.approx(325, abs=1),
                    timeout=2000)
    _press(window, Qt.Key.Key_Up)
    qtbot.waitUntil(lambda: strip.property("contentY") == pytest.approx(0, abs=1),
                    timeout=2000)
    assert _focused(quick_window) == "layout_continuous"
    assert_quiet(quick_window)


# 7.2-7
def test_the_fit_rows_show_their_keys(qtbot, make_view, quick_window, find, named_items,
                                      assert_quiet):
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtTest import QTest

    window = _active(qtbot, quick_window)
    make_view("single")
    page, _strip = _open(qtbot, quick_window, find)
    button = find(page, "readerView")
    centre = QPointF(button.property("width") / 2, button.property("height") / 2)
    QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     button.mapToScene(centre).toPoint())
    menu = find(window, "viewMenu")
    qtbot.waitUntil(lambda: menu.property("opened") is True, timeout=2000)
    for fit, key in (("page", "B"), ("width", "W"), ("height", "H"), ("original", "O")):
        (hint,) = named_items(_row(menu, f"view_fit_{fit}"), "menuHint")
        assert hint.property("text") == key
        assert hint.property("visible") is True
    (none,) = named_items(_row(menu, "view_direction_rtl"), "menuHint")
    assert none.property("visible") is False
    assert_quiet(quick_window)


def _button_click(window, point, back):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    button = Qt.MouseButton.BackButton if back else Qt.MouseButton.ForwardButton
    QTest.mouseClick(window, button, Qt.KeyboardModifier.NoModifier, point)


def test_the_back_and_forward_buttons_turn_one_view(qtbot, make_view, quick_window, find,
                                                     assert_quiet):
    window = _active(qtbot, quick_window)
    vm = make_view("single").vm
    _open(qtbot, quick_window, find)
    vm.setOption("direction", "ltr")
    centre = _point(0.5)
    _click(window, centre)  # a left click in the centre turns nothing
    _button_click(window, centre, back=False)
    _view(qtbot, vm, 1)  # one view, not two: the left click did not turn
    _button_click(window, centre, back=False)
    _view(qtbot, vm, 2)
    _button_click(window, centre, back=True)
    _view(qtbot, vm, 1)
    assert_quiet(quick_window)


def test_a_wheel_notch_with_pixels_scrolls_by_lines(qtbot, make_view, quick_window, find,
                                                    assert_quiet):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QGuiApplication

    make_view("continuous")
    _page, strip = _open(qtbot, quick_window, find)
    window = quick_window.window
    lines = QGuiApplication.styleHints().wheelScrollLines()
    # Wayland: a wheel notch with 15 px and no scroll phase reaches the
    # view-model without its pixels, so it moves the lines.
    _wheel(window, 550, 400, -120, pixel_y=-15)
    qtbot.waitUntil(lambda: strip.property("contentY") == pytest.approx(lines * 20),
                    timeout=2000)
    # A touchpad gesture's pixels reach it and are the distance.
    _wheel(window, 550, 400, -296, pixel_y=-37, phase=Qt.ScrollPhase.ScrollUpdate)
    qtbot.waitUntil(lambda: strip.property("contentY") == pytest.approx(lines * 20 + 37),
                    timeout=2000)
    assert strip.property("contentX") == 0
    assert_quiet(quick_window)
