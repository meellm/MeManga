"""The title bar: wordmark, page tabs, bell and "Add manga"."""

from __future__ import annotations

import pytest

from .conftest import reported_check

LABELS = ["Library", "Search", "Downloads", "Sources", "Settings"]
PAGES = ["library", "search", "downloads", "sources", "settings"]

PALETTE = """import QtQuick
import MeManga.Theme
Item {
    property color ink: Theme.palette.ink
    property color ink2: Theme.palette.ink2
}
"""

ADD_COUNTER = """import QtQuick
Item {
    id: root
    property int adds: 0
    Connections {
        target: root.Window.window
        function onAddRequested() { root.adds++ }
    }
}
"""


def _tabs(quick_window, find, named_items):
    bar = find(quick_window.window, "tabBar")
    tabs = sorted(named_items(bar, "tab"), key=lambda t: t.property("x"))
    return bar, tabs


def _one(named_items, item, name):
    (found,) = named_items(item, name)
    return found


def _accessible(item):
    for child in item.children():
        if child.metaObject().className().startswith("QQuickAccessibleAttached"):
            return child
    raise AssertionError("no Accessible attached object")


def _activate(qtbot, quick_window):
    window = quick_window.window
    window.requestActivate()
    qtbot.waitUntil(window.isActive, timeout=2000)


def _key(quick_window, key, modifier=None):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    QTest.keyClick(quick_window.window, key, modifier or Qt.KeyboardModifier.NoModifier)


def _click(quick_window, item):
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtTest import QTest

    centre = item.mapToScene(QPointF(item.property("width") / 2, item.property("height") / 2))
    QTest.mouseClick(quick_window.window, Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier, centre.toPoint())


def _focused(quick_window):
    return quick_window.window.activeFocusItem()


def test_five_tabs_in_order_with_their_labels(quick_window, find, named_items, assert_quiet):
    _bar, tabs = _tabs(quick_window, find, named_items)
    assert [t.property("page") for t in tabs] == PAGES
    assert [_one(named_items, t, "tabLabel").property("text") for t in tabs] == LABELS
    gaps = [b.property("x") - (a.property("x") + a.property("width"))
            for a, b in zip(tabs, tabs[1:])]
    assert gaps == [pytest.approx(22)] * 4
    assert_quiet(quick_window)


def test_library_tab_is_selected_at_start(quick_window, find, named_items, make_item,
                                          assert_quiet):
    colours = make_item(PALETTE)
    _bar, tabs = _tabs(quick_window, find, named_items)
    assert [t.property("selected") for t in tabs] == [True, False, False, False, False]
    for tab in tabs:
        label = _one(named_items, tab, "tabLabel")
        line = _one(named_items, tab, "tabLine")
        selected = tab.property("selected")
        assert label.property("color") == colours.property("ink" if selected else "ink2")
        assert line.property("visible") is selected
    assert_quiet(quick_window)


def test_tab_line_is_two_pixels_at_the_bottom_of_the_bar(quick_window, find, named_items,
                                                         assert_quiet):
    from PySide6.QtCore import QPointF

    _bar, tabs = _tabs(quick_window, find, named_items)
    line = _one(named_items, tabs[0], "tabLine")
    assert line.property("height") == pytest.approx(2)
    assert line.property("width") == pytest.approx(tabs[0].property("width"))
    top = line.mapToScene(QPointF(0, 0)).y()
    assert top + 2 == pytest.approx(54)
    assert_quiet(quick_window)


def test_tabs_are_one_tab_stop(quick_window, find, named_items, assert_quiet):
    nav = quick_window.services.nav
    _bar, tabs = _tabs(quick_window, find, named_items)

    def stops():
        return [t.property("page") for t in tabs if t.property("activeFocusOnTab")]

    assert stops() == ["library"]
    nav.go("downloads")
    assert stops() == ["downloads"]
    nav.go("notifications")
    assert stops() == ["library"]
    assert_quiet(quick_window)


def test_left_right_move_focus_without_changing_the_page(qtbot, quick_window, find,
                                                         named_items, assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    nav = quick_window.services.nav
    _bar, tabs = _tabs(quick_window, find, named_items)
    tabs[0].forceActiveFocus(Qt.FocusReason.TabFocusReason)
    _key(quick_window, Qt.Key.Key_Left)  # no wrap
    assert tabs[0].property("activeFocus") is True
    _key(quick_window, Qt.Key.Key_Right)
    _key(quick_window, Qt.Key.Key_Right)
    assert tabs[2].property("activeFocus") is True
    assert tabs[2].property("visualFocus") is True
    _key(quick_window, Qt.Key.Key_Left)
    assert tabs[1].property("activeFocus") is True
    for _ in range(6):
        _key(quick_window, Qt.Key.Key_Right)
    assert tabs[4].property("activeFocus") is True
    assert nav.page == "library"
    assert_quiet(quick_window)


def test_return_and_space_open_the_focused_tab(qtbot, quick_window, find, named_items,
                                               assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    nav = quick_window.services.nav
    _bar, tabs = _tabs(quick_window, find, named_items)
    tabs[0].forceActiveFocus(Qt.FocusReason.TabFocusReason)
    for key, page in ((Qt.Key.Key_Return, "search"), (Qt.Key.Key_Space, "downloads"),
                      (Qt.Key.Key_Enter, "sources")):
        _key(quick_window, Qt.Key.Key_Right)
        _key(quick_window, key)
        assert nav.page == page, key
    # The tab keeps the focus after opening its page.
    assert tabs[3].property("activeFocus") is True
    assert_quiet(quick_window)


def test_shortcut_page_change_leaves_one_tab_stop_after_focus_moves(
        qtbot, quick_window, find, named_items, assert_quiet):
    # Qt 6.8 refuses to take activeFocusOnTab from the focused tab (with a
    # warning); the focused tab stays a stop until the focus moves on.
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    nav = quick_window.services.nav
    _bar, tabs = _tabs(quick_window, find, named_items)
    tabs[0].forceActiveFocus(Qt.FocusReason.TabFocusReason)
    _key(quick_window, Qt.Key.Key_2, Qt.KeyboardModifier.ControlModifier)
    assert nav.page == "search"
    assert tabs[0].property("activeFocus") is True
    _key(quick_window, Qt.Key.Key_Tab)
    # The next stop after the tabs: the check status.
    assert _focused(quick_window).objectName() == "statusIndicator"
    assert [t.property("page") for t in tabs if t.property("activeFocusOnTab")] == ["search"]
    assert_quiet(quick_window)


def test_backtab_after_a_shortcut_page_change_leaves_the_tabs(
        qtbot, quick_window, find, named_items, assert_quiet):
    # The mirror of the test above: the selected tab sits before the
    # focused one, where Qt's own chain would stop.
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    nav = quick_window.services.nav
    _bar, tabs = _tabs(quick_window, find, named_items)
    tabs[3].forceActiveFocus(Qt.FocusReason.TabFocusReason)
    _key(quick_window, Qt.Key.Key_2, Qt.KeyboardModifier.ControlModifier)
    assert nav.page == "search"
    assert tabs[3].property("activeFocus") is True
    _key(quick_window, Qt.Key.Key_Backtab)
    assert _focused(quick_window) is not None
    assert not any(t.property("activeFocus") for t in tabs)
    assert [t.property("page") for t in tabs if t.property("activeFocusOnTab")] == ["search"]
    assert_quiet(quick_window)


def test_tab_with_shift_leaves_the_tabs_backward(qtbot, quick_window, find, named_items,
                                                 assert_quiet):
    # Some virtual and remote keyboards send Shift+Tab as Tab with Shift,
    # not as Backtab: it goes where Backtab goes.
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    _bar, tabs = _tabs(quick_window, find, named_items)
    tabs[0].forceActiveFocus(Qt.FocusReason.TabFocusReason)
    _key(quick_window, Qt.Key.Key_Backtab)
    backward = _focused(quick_window)
    assert backward is not None and backward not in tabs
    tabs[0].forceActiveFocus(Qt.FocusReason.TabFocusReason)
    _key(quick_window, Qt.Key.Key_Tab, Qt.KeyboardModifier.ShiftModifier)
    assert _focused(quick_window) == backward
    tabs[0].forceActiveFocus(Qt.FocusReason.TabFocusReason)
    _key(quick_window, Qt.Key.Key_Tab)
    assert _focused(quick_window).objectName() == "statusIndicator"
    assert_quiet(quick_window)


def test_bell_opens_notifications_and_shows_selected(qtbot, quick_window, find, named_items,
                                                     assert_quiet):
    nav = quick_window.services.nav
    bell = find(quick_window.window, "bellButton")
    assert bell.property("selected") is False
    _click(quick_window, bell)
    assert nav.page == "notifications"
    assert bell.property("selected") is True
    _bar, tabs = _tabs(quick_window, find, named_items)
    assert [t.property("selected") for t in tabs] == [False] * 5
    assert_quiet(quick_window)


def test_add_button_emits_add_requested(quick_window, find, make_item, assert_quiet):
    counter = make_item(ADD_COUNTER)
    nav = quick_window.services.nav
    serial = nav.serial
    _click(quick_window, find(quick_window.window, "addButton"))
    assert counter.property("adds") == 1
    assert (nav.page, nav.serial) == ("library", serial)
    # The window opens the "Add manga" dialog for it.
    dialogs = quick_window.services.dialogs
    assert (dialogs.depth, dialogs.kind) == (1, "add")
    assert_quiet(quick_window)


def test_title_bar_fits_at_the_minimum_width(qtbot, quick_window, find, assert_quiet):
    window = quick_window.window
    window.resize(900, 600)
    # The window's own width follows resize() at once; its items follow
    # when the platform delivers the resize.
    qtbot.waitUntil(lambda: window.contentItem().width() == pytest.approx(900), timeout=2000)
    bar = find(window, "titleBar")
    qtbot.waitUntil(lambda: bar.property("width") == pytest.approx(900), timeout=2000)

    def span(name):
        item = find(window, name)
        x = item.property("x")
        return x, x + item.property("width")

    brand, tabs, slot = span("brand"), span("tabBar"), span("statusSlot")
    bell, add = span("bellButton"), span("addButton")
    assert brand[0] == pytest.approx(20)
    assert tabs[0] == pytest.approx(brand[1] + 22)
    assert slot[0] == pytest.approx(tabs[1] + 22)
    assert slot[1] - slot[0] >= 0
    assert slot[1] <= bell[0] - 22 + 1e-6
    assert add[0] == pytest.approx(bell[1] + 10)
    assert add[1] == pytest.approx(900 - 20)
    assert_quiet(quick_window)



def test_add_button_sits_on_a_whole_pixel_rounded_up(quick_window, find, assert_quiet):
    import math

    bar = find(quick_window.window, "titleBar")
    add = find(quick_window.window, "addButton")
    y = add.property("y")
    assert y == math.ceil((bar.property("height") - add.property("height")) / 2)
    assert y == int(y)
    assert_quiet(quick_window)


def test_tab_pitch_is_label_width_plus_gap(quick_window, find, named_items, assert_quiet):
    _bar, tabs = _tabs(quick_window, find, named_items)
    for left, right in zip(tabs[:3], tabs[1:4]):
        pitch = right.property("x") - left.property("x")
        assert pitch == pytest.approx(left.property("width") + 22, abs=0.51)
    line = _one(named_items, tabs[0], "tabLine")
    assert line.property("width") == pytest.approx(tabs[0].property("width"), abs=0.51)
    assert_quiet(quick_window)


def test_names_for_assistive_tech(quick_window, find, named_items, accessibility,
                                  assert_quiet):
    _bar, tabs = _tabs(quick_window, find, named_items)
    accessibility.start()
    names = [_accessible(t).property("name") for t in tabs]
    assert names == LABELS
    assert reported_check(tabs[0]) == (True, True)
    assert reported_check(tabs[1]) == (True, False)
    assert _accessible(find(quick_window.window, "tabBar")).property("name") == "Pages"
    assert _accessible(find(quick_window.window, "bellButton")).property("name") == "Notifications"
    assert _accessible(find(quick_window.window, "addButton")).property("name") == "Add manga"
    assert_quiet(quick_window)


def test_wordmark_unchanged(quick_window, find, assert_quiet):
    brand = find(quick_window.window, "brand")
    assert brand.property("text") == "MeManga"
    assert brand.property("x") == pytest.approx(20)
    assert brand.property("font").family() == "Instrument Serif"
    assert brand.property("font").pixelSize() == 24
    assert_quiet(quick_window)
