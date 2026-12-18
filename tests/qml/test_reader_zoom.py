"""The reader's zoom and pointer input in the engine: a plain wheel over
the pages scrolls them at once (the strip does not flick), Ctrl+wheel
zooms at the pointer, the zoom group at the bar's right, a left drag
that pans once past 6 px, and the zoom keys on the page and on a bar
control."""

from __future__ import annotations

import pytest

from .reader_fakes import Readers
from .test_reader_strip import _box, _focused, _item, _open

BODY_TOP = 54


@pytest.fixture
def make_view(quick_services, tmp_path, monkeypatch):
    """make_view(mode): see ``reader_fakes.Readers``."""
    readers = Readers(quick_services, tmp_path, monkeypatch)
    yield readers.make
    readers.close()


def _wheel(window, x, y, angle_y, modifiers=None, pixel_y=0, phase=None):
    """A mouse wheel event at (x, y) of the window, sent to it; with
    ``pixel_y`` px and ``phase`` (none: an ordinary mouse wheel)."""
    from PySide6.QtCore import QCoreApplication, QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent

    position = QPointF(x, y)
    event = QWheelEvent(position, QPointF(window.mapToGlobal(position.toPoint())),
                        QPoint(0, pixel_y), QPoint(0, angle_y), Qt.MouseButton.NoButton,
                        modifiers or Qt.KeyboardModifier.NoModifier,
                        phase or Qt.ScrollPhase.NoScrollPhase, False)
    QCoreApplication.sendEvent(window, event)


def _click(window, item):
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtTest import QTest

    centre = QPointF(item.property("width") / 2, item.property("height") / 2)
    QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     item.mapToScene(centre).toPoint())


def _active(qtbot, quick_window):
    window = quick_window.window
    window.requestActivate()
    qtbot.waitUntil(window.isActive, timeout=2000)
    return window


# 7.2-1
def test_a_plain_wheel_scrolls_the_strip_at_once(qtbot, make_view, quick_window, find,
                                                 assert_quiet):
    from PySide6.QtGui import QGuiApplication

    make_view("continuous")
    _page, strip = _open(qtbot, quick_window, find)
    assert strip.property("interactive") is False
    lines = QGuiApplication.styleHints().wheelScrollLines()
    _wheel(quick_window.window, 550, 400, -120)
    qtbot.waitUntil(lambda: strip.property("contentY") == pytest.approx(lines * 20),
                    timeout=2000)
    assert strip.property("contentX") == 0
    assert_quiet(quick_window)


# 7.2-2
def test_ctrl_wheel_zooms_at_the_pointer(qtbot, make_view, quick_window, find, assert_quiet):
    from PySide6.QtCore import Qt

    reader = make_view("continuous")
    _page, strip = _open(qtbot, quick_window, find)
    item = _item(strip, 0)
    x, y, width, height = _box(item)
    before = ((550 - x) / width, (400 - y) / height)
    _wheel(quick_window.window, 550, 400, 120, Qt.KeyboardModifier.ControlModifier)
    qtbot.waitUntil(lambda: reader.vm.property("zoomText") == "110%", timeout=2000)
    qtbot.waitUntil(lambda: _item(strip, 0).property("width")
                    == pytest.approx(width * 1.1, abs=1), timeout=2000)
    x, y, width, height = _box(_item(strip, 0))
    assert abs((550 - x) / width - before[0]) * width <= 2
    assert abs((400 - y) / height - before[1]) * height <= 2
    assert_quiet(quick_window)


# 7.2-3
def test_the_zoom_group_and_its_buttons(qtbot, make_view, quick_window, find, assert_quiet):
    reader = make_view("continuous")
    page, _strip = _open(qtbot, quick_window, find)
    group = find(page, "readerZoom")
    zoom_out, zoom_in = find(page, "readerZoomOut"), find(page, "readerZoomIn")
    # 6 px before the fullscreen button (34 wide, 14 px from the right).
    assert _box(group) == pytest.approx((942, 13, 104, 28), abs=1)
    assert _box(zoom_out) == pytest.approx((942, 13, 30, 28), abs=1)
    assert _box(find(page, "readerZoomLabel")) == pytest.approx((972, 13, 44, 28), abs=1)
    assert _box(zoom_in) == pytest.approx((1016, 13, 30, 28), abs=1)
    view = find(page, "readerView")
    assert _box(view)[0] + view.property("width") == pytest.approx(932, abs=1)
    text = find(page, "readerZoomText")
    assert text.property("text") == "100%"
    _click(quick_window.window, zoom_in)
    qtbot.waitUntil(lambda: text.property("text") == "110%", timeout=2000)
    # 100, 90, 75, 67, 50: the last step disables "−".
    for _ in range(5):
        _click(quick_window.window, zoom_out)
    qtbot.waitUntil(lambda: reader.vm.property("zoomText") == "50%", timeout=2000)
    assert zoom_out.property("enabled") is False
    assert zoom_in.property("enabled") is True
    assert_quiet(quick_window)


# 7.2-4
def test_a_left_drag_pans_past_the_threshold(qtbot, make_view, quick_window, find,
                                             assert_quiet):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    make_view("continuous")
    page, strip = _open(qtbot, quick_window, find)
    pointer = find(page, "readerInput")
    window = quick_window.window
    assert pointer.property("cursorName") == "open"  # the strip is taller than the view
    left, none = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
    QTest.mousePress(window, left, none, QPoint(550, 400))
    QTest.mouseMove(window, QPoint(550, 395))
    assert strip.property("contentY") == 0  # under the threshold
    QTest.mouseMove(window, QPoint(550, 380))
    QTest.mouseMove(window, QPoint(550, 360))
    qtbot.waitUntil(lambda: strip.property("contentY") == pytest.approx(40), timeout=2000)
    assert pointer.property("cursorName") == "closed"
    QTest.mouseRelease(window, left, none, QPoint(550, 360))
    qtbot.waitUntil(lambda: pointer.property("cursorName") == "open", timeout=2000)
    assert strip.property("contentY") == pytest.approx(40)
    assert_quiet(quick_window)


# 7.2-5
def test_the_zoom_keys_on_the_page_and_on_a_bar_control(qtbot, make_view, quick_window,
                                                        find, assert_quiet):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    window = _active(qtbot, quick_window)
    reader = make_view("single")
    _open(qtbot, quick_window, find)
    qtbot.waitUntil(lambda: _focused(quick_window) == "readerKeys", timeout=2000)
    QTest.keyClick(window, Qt.Key.Key_Plus)
    assert reader.vm.property("zoomText") == "110%"
    QTest.keyClick(window, Qt.Key.Key_Tab)
    QTest.keyClick(window, Qt.Key.Key_Tab)
    assert _focused(quick_window) == "layout_continuous"
    QTest.keyClick(window, Qt.Key.Key_Minus)
    assert reader.vm.property("zoomText") == "100%"
    assert _focused(quick_window) == "layout_continuous"
    assert reader.vm.property("layout") == "single"
    assert_quiet(quick_window)


def test_a_paged_page_zooms_with_the_keys(qtbot, make_view, quick_window, find,
                                          assert_quiet):
    reader = make_view("single")
    _page, strip = _open(qtbot, quick_window, find)
    qtbot.waitUntil(lambda: _item(strip, 0) is not None
                    and _box(_item(strip, 0))[3] == pytest.approx(614, abs=1), timeout=2000)
    reader.vm.zoomIn()
    qtbot.waitUntil(lambda: _box(_item(strip, 0))[2:] == pytest.approx((450, 675), abs=1),
                    timeout=2000)
    assert _box(_item(strip, 0))[1] == pytest.approx(BODY_TOP + 18 - strip.property("contentY"),
                                                     abs=1)
    assert_quiet(quick_window)
