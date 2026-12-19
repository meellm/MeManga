"""PageScroller: centred, capped content scrolled by wheel, keys and focus,
never by dragging."""

from __future__ import annotations

import pytest

HEADER = "import QtQuick\nimport MeManga.Controls\n"


def _scroller(make_item, width=1100, extra="", content=""):
    return make_item(HEADER + f"""PageScroller {{
        width: {width}; height: 400
        {extra}
        Rectangle {{ objectName: "tall"; width: parent.width; height: 1500; color: "transparent" }}
        {content}
    }}""")


def _one(named_items, item, name):
    (found,) = named_items(item, name)
    return found


def _activate(qtbot, quick_window):
    window = quick_window.window
    window.requestActivate()
    qtbot.waitUntil(window.isActive, timeout=2000)


def _key(quick_window, key):
    from PySide6.QtTest import QTest

    QTest.keyClick(quick_window.window, key)


def _scene(item, x, y):
    from PySide6.QtCore import QPointF

    return item.mapToScene(QPointF(x, y))


def _wheel(quick_window, item, dy, pixels=0, phase=None):
    """A wheel event over ``item``: ``dy`` units and ``pixels`` px, with
    ``phase`` (none: an ordinary mouse wheel)."""
    from PySide6.QtCore import QCoreApplication, QPoint, Qt
    from PySide6.QtGui import QWheelEvent

    pos = _scene(item, 50, 50)
    event = QWheelEvent(pos, quick_window.window.mapToGlobal(pos), QPoint(0, pixels),
                        QPoint(0, dy), Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                        phase or Qt.ScrollPhase.NoScrollPhase, False)
    QCoreApplication.sendEvent(quick_window.window, event)


def _max_y(scroller):
    return scroller.property("contentHeight") - scroller.property("height")


@pytest.mark.parametrize("width, extra, expected", [
    (1100, "", 1100 - 2 * 33),
    (1600, "", 1280),
    (1100, "maxWidth: 920", 920),
])
def test_content_is_centred_and_capped(quick_window, make_item, named_items, assert_quiet,
                                       width, extra, expected):
    scroller = _scroller(make_item, width, extra)
    column = _one(named_items, scroller, "pageColumn")
    assert column.property("width") == pytest.approx(expected)
    assert column.property("x") == pytest.approx((width - expected) / 2)
    assert_quiet(quick_window)


def test_content_height_includes_the_paddings(quick_window, make_item, named_items, assert_quiet):
    scroller = _scroller(make_item)
    assert scroller.property("contentHeight") == pytest.approx(1500 + 14 + 56)
    assert _one(named_items, scroller, "pageColumn").property("y") == pytest.approx(14)
    assert_quiet(quick_window)


def test_wheel_scrolls_and_stops_at_the_ends(quick_window, make_item, assert_quiet):
    scroller = _scroller(make_item)
    _wheel(quick_window, scroller, -120)
    assert scroller.property("contentY") == pytest.approx(60)
    for _ in range(40):
        _wheel(quick_window, scroller, -120)
    assert scroller.property("contentY") == pytest.approx(_max_y(scroller))
    for _ in range(40):
        _wheel(quick_window, scroller, 120)
    assert scroller.property("contentY") == pytest.approx(0)
    assert_quiet(quick_window)


def test_a_wheel_notch_with_pixels_scrolls_a_notch(quick_window, make_item, assert_quiet):
    from PySide6.QtCore import Qt

    scroller = _scroller(make_item)
    # Wayland: a wheel notch with 15 px and no scroll phase.
    _wheel(quick_window, scroller, -120, pixels=-15)
    assert scroller.property("contentY") == pytest.approx(60)
    # A touchpad gesture moves by its pixels, also at 296 units.
    _wheel(quick_window, scroller, -296, pixels=-37, phase=Qt.ScrollPhase.ScrollUpdate)
    assert scroller.property("contentY") == pytest.approx(97)
    assert_quiet(quick_window)


def test_dragging_with_the_mouse_does_not_scroll(quick_window, make_item, assert_quiet):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    scroller = _scroller(make_item)
    window = quick_window.window
    start = _scene(scroller, 50, 300).toPoint()
    end = _scene(scroller, 50, 20).toPoint()
    QTest.mousePress(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start)
    for step in range(1, 11):
        QTest.mouseMove(window, QPoint(start.x(), start.y() + (end.y() - start.y()) * step // 10))
    QTest.mouseRelease(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, end)
    assert scroller.property("contentY") == pytest.approx(0)
    assert_quiet(quick_window)


def test_page_keys_scroll_from_a_focused_button_inside(qtbot, quick_window, make_item,
                                                       named_items, assert_quiet):
    from PySide6.QtCore import Qt

    scroller = _scroller(make_item, content='PillButton { objectName: "inner"; text: "Go" }')
    button = _one(named_items, scroller, "inner")
    _activate(qtbot, quick_window)
    button.forceActiveFocus(Qt.FocusReason.MouseFocusReason)
    _key(quick_window, Qt.Key.Key_PageDown)
    assert scroller.property("contentY") == pytest.approx(400 * 0.85)
    _key(quick_window, Qt.Key.Key_End)
    assert scroller.property("contentY") == pytest.approx(_max_y(scroller))
    _key(quick_window, Qt.Key.Key_PageUp)
    assert scroller.property("contentY") == pytest.approx(_max_y(scroller) - 400 * 0.85)
    _key(quick_window, Qt.Key.Key_Home)
    assert scroller.property("contentY") == pytest.approx(0)
    _key(quick_window, Qt.Key.Key_Down)  # plain arrows are not page keys
    assert scroller.property("contentY") == pytest.approx(0)
    assert_quiet(quick_window)


def test_keys_used_by_a_text_field_do_not_scroll(qtbot, quick_window, make_item, named_items,
                                                 assert_quiet):
    from PySide6.QtCore import Qt

    scroller = _scroller(make_item, content='TextField { objectName: "field"; label: "Filter" }')
    field = _one(named_items, scroller, "field")
    scroller.setProperty("contentY", 300)
    _activate(qtbot, quick_window)
    field.forceActiveFocus(Qt.FocusReason.MouseFocusReason)
    _key(quick_window, Qt.Key.Key_Home)
    _key(quick_window, Qt.Key.Key_End)
    assert scroller.property("contentY") == pytest.approx(300)
    assert_quiet(quick_window)


def _visible_in(scroller, item):
    from PySide6.QtCore import QPointF

    top = item.mapToItem(scroller, QPointF(0, 0)).y()
    return 0 <= top and top + item.property("height") <= scroller.property("height")


def test_tab_focus_scrolls_the_control_into_view(qtbot, quick_window, make_item, named_items,
                                                 assert_quiet):
    from PySide6.QtCore import QPointF, Qt

    scroller = _scroller(make_item, content='PillButton { objectName: "inner"; text: "Go" }')
    button = _one(named_items, scroller, "inner")
    assert not _visible_in(scroller, button)
    _activate(qtbot, quick_window)
    button.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    assert _visible_in(scroller, button)
    top = button.mapToItem(scroller, QPointF(0, 0)).y()
    assert top + button.property("height") + 12 == pytest.approx(400, abs=0.5)
    assert_quiet(quick_window)


def test_pointer_focus_does_not_scroll(qtbot, quick_window, make_item, named_items, assert_quiet):
    from PySide6.QtCore import Qt

    scroller = _scroller(make_item, content='PillButton { objectName: "inner"; text: "Go" }')
    _activate(qtbot, quick_window)
    _one(named_items, scroller, "inner").forceActiveFocus(Qt.FocusReason.MouseFocusReason)
    assert scroller.property("contentY") == pytest.approx(0)
    assert_quiet(quick_window)


def test_scroller_is_not_a_tab_stop(quick_window, make_item, assert_quiet):
    scroller = _scroller(make_item)
    assert scroller.property("activeFocusOnTab") is False
    assert scroller.property("interactive") is False
    assert_quiet(quick_window)
