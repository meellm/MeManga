"""Menu, MenuItem, MenuSection and MenuSeparator."""

from __future__ import annotations

import pytest

from .test_library_shelf import _wait_for

MENU = """
import QtQuick
import MeManga.Controls

Item {
    id: holder

    width: 10; height: 10
    property int triggered: 0
    property string lastTriggered: ""
    property QtObject menu: m
    property color panelBorder: {
        const c = m.background.children
        for (let i = 0; i < c.length; ++i)
            if (c[i].objectName === "menuPanel")
                return c[i].border.color
        return "transparent"
    }

    // Python opens the menu by setting `request` (1: below the holder,
    // 2: at atX, atY, 3: below the holder with the last row made current
    // and focused, as an opening from the keyboard does, 4: as 3 with the
    // "auto" row, the list measured in the same call into `measured`).
    property int request: 0
    property real atX: 0
    property real atY: 0
    property var measured: ({})
    onRequestChanged: {
        if (request === 1) {
            m.openAt(holder, 0, holder.height, -1)
        } else if (request === 2) {
            m.popup(atX, atY)
        } else if (request === 3) {
            m.openAt(holder, 0, holder.height, m.count - 1)
        } else if (request === 4) {
            m.openAt(holder, 0, holder.height, 5)
            const list = m.contentItem
            let sum = 0
            let firstY = -1
            for (let i = 0; i < m.count; ++i) {
                const row = m.itemAt(i)
                if (row && row.visible) {
                    sum += row.height
                    if (firstY < 0)
                        firstY = row.y
                }
            }
            measured = {listH: list.height, rowsSum: sum, contentY: list.contentY,
                        originY: list.originY, firstY: firstY,
                        focused: m.itemAt(5).activeFocus}
        }
        request = 0
    }
    function note(item) { triggered++; lastTriggered = item.text }

    Menu {
        id: m

        objectName: "menu"

        MenuSection { objectName: "section"; text: "Layout" }
        MenuItem { id: a; objectName: "single"; text: "Single page"; radio: true; checkable: true
                   checked: true; hint: "1"; onTriggered: holder.note(a) }
        MenuItem { id: b; objectName: "double"; text: "Double page"; radio: true; checkable: true
                   hint: "2"; onTriggered: holder.note(b) }
        MenuSeparator { objectName: "separator" }
        MenuItem { id: c; objectName: "reset"; text: "Reset this series"; enabled: false
                   onTriggered: holder.note(c) }
        MenuItem { id: d; objectName: "auto"; text: "Auto-advance"; withToggle: true
                   checkable: true; checked: true; onTriggered: holder.note(d) }
        MenuItem { id: e; objectName: "remove"; text: "Remove from library"; danger: true
                   onTriggered: holder.note(e) }
    }
}
"""

# A first row shown only sometimes, opened from the keyboard: the row to
# highlight is chosen while the menu is still closed.
FIRST_ROW = """
import QtQuick
import MeManga.Controls

Item {
    id: holder

    width: 10; height: 10
    property bool shown: true
    property int chosen: -2
    property QtObject menu: m
    property int request: 0
    onRequestChanged: {
        if (request === 1) {
            chosen = m.edgeIndex(1)
            m.openAt(holder, 0, holder.height, chosen)
        }
        request = 0
    }

    Menu {
        id: m

        objectName: "menu"

        MenuItem { objectName: "first"; text: "Continue"; visible: holder.shown
                   enabled: holder.shown; height: visible ? implicitHeight : 0 }
        MenuItem { objectName: "second"; text: "Check for updates" }
    }
}
"""

INK, INK3, RED, SURFACE, LINE, SUNK2 = (
    "#f1ecdf", "#a59e8b", "#e08377", "#231f19", "#39332a", "#2c2720")


def _hex(color):
    from PySide6.QtGui import QColor

    return color.name(QColor.NameFormat.HexRgb).lower()


def _child(holder, name):
    from PySide6.QtCore import QObject

    found = holder.findChild(QObject, name)
    assert found is not None, name
    return found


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
    _wait_for(qtbot, window.isActive, window.activeChanged)


def _open(qtbot, holder, at=None):
    menu = holder.property("menu")
    if at is None:
        holder.setProperty("request", 1)
    else:
        holder.setProperty("atX", at[0])
        holder.setProperty("atY", at[1])
        holder.setProperty("request", 2)
    qtbot.waitUntil(lambda: menu.property("opened") is True, timeout=2000)
    return menu


def _key(quick_window, key):
    from PySide6.QtTest import QTest

    QTest.keyClick(quick_window.window, key)


def _click(quick_window, item):
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtTest import QTest

    centre = item.mapToScene(QPointF(item.property("width") / 2, item.property("height") / 2))
    QTest.mouseClick(quick_window.window, Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier, centre.toPoint())


def _closed(qtbot, menu):
    # The popup is hidden when its exit transition ends.
    _wait_for(qtbot, lambda: menu.property("visible") is False, menu.visibleChanged)


def test_menu_panel_look(qtbot, quick_window, make_item, assert_quiet):
    holder = make_item(MENU)
    menu = _open(qtbot, holder)
    panel = _child(holder, "menuPanel")
    assert menu.property("width") == pytest.approx(264)
    assert panel.property("radius") == pytest.approx(16)
    assert _hex(panel.property("color")) == SURFACE
    assert _hex(holder.property("panelBorder")) == LINE
    assert_quiet(quick_window)


def test_menu_opens_and_lists_items(qtbot, quick_window, make_item, assert_quiet):
    holder = make_item(MENU)
    menu = _open(qtbot, holder)
    assert menu.property("count") == 7
    assert menu.property("y") == pytest.approx(10)  # below the holder
    for name, text in (("single", "Single page"), ("remove", "Remove from library")):
        assert _child(holder, name).property("visible") is True
        assert _child(holder, name).property("text") == text
    assert _child(holder, "menuSectionText").property("text") == "Layout"
    assert_quiet(quick_window)


def test_menu_stays_inside_the_window(qtbot, quick_window, make_item, assert_quiet):
    holder = make_item(MENU)
    window = quick_window.window
    menu = _open(qtbot, holder, at=(window.width() - 10, window.height() - 10))
    assert menu.property("x") + menu.property("width") <= window.width() - 8 + 0.5
    assert menu.property("y") + menu.property("height") <= window.height() - 8 + 0.5
    assert menu.property("x") >= 8 - 0.5 and menu.property("y") >= 8 - 0.5
    assert_quiet(quick_window)


def test_a_row_made_current_on_opening_leaves_the_menu_at_its_top(qtbot, quick_window,
                                                                 make_item, assert_quiet):
    holder = make_item(MENU)
    _activate(qtbot, quick_window)
    menu = holder.property("menu")
    holder.setProperty("request", 3)
    qtbot.waitUntil(lambda: menu.property("opened") is True, timeout=2000)
    rows = menu.property("contentItem")

    # The list is as high as its rows (the list's own children are not only
    # the rows, so they are not counted).
    def laid_out():
        rows_height = menu.property("rowsHeight")
        return (rows_height > 0 and rows.property("contentHeight") > 0
                and rows.property("height") == pytest.approx(rows_height, abs=0.5)
                and rows.property("height") >= rows.property("contentHeight") - 0.5)

    # The whole menu fits, so its list is not scrolled to the current row.
    try:
        qtbot.waitUntil(laid_out, timeout=2000)
    except qtbot.TimeoutError:
        focus = quick_window.window.activeFocusItem()
        raise AssertionError(
            f"listH={rows.property('height')} rowsH={menu.property('rowsHeight')} "
            f"contentH={rows.property('contentHeight')} "
            f"contentY={rows.property('contentY')} originY={rows.property('originY')} "
            f"current={menu.property('currentIndex')} "
            f"focusItem={focus.objectName() if focus else None}") from None
    assert rows.property("contentY") == pytest.approx(rows.property("originY"))
    assert menu.property("currentIndex") == 6
    assert _child(holder, "remove").property("activeFocus") is True
    assert_quiet(quick_window)



def test_a_keyboard_opening_is_laid_out_when_it_returns(qtbot, quick_window, make_item,
                                                        assert_quiet):
    holder = make_item(MENU)
    _activate(qtbot, quick_window)
    holder.setProperty("request", 4)
    # Read in the call that opened the menu, before any event was processed
    # (a JavaScript object reaches Python as a QJSValue).
    measured = holder.property("measured")
    if hasattr(measured, "toVariant"):
        measured = measured.toVariant()
    assert measured["listH"] == pytest.approx(measured["rowsSum"], abs=0.5)
    assert measured["rowsSum"] > 0
    assert measured["contentY"] == pytest.approx(measured["originY"])
    assert measured["firstY"] == pytest.approx(0)
    assert measured["focused"] is True
    menu = holder.property("menu")
    qtbot.waitUntil(lambda: menu.property("opened") is True, timeout=2000)
    assert menu.property("currentIndex") == 5
    assert_quiet(quick_window)


TALL_MENU = """
import QtQuick
import MeManga.Controls

Item {
    id: holder

    width: 10; height: 10
    property QtObject menu: m
    property int request: 0
    onRequestChanged: {
        if (request === 1)
            m.openAt(holder, 0, holder.height, 0)
        request = 0
    }

    Menu {
        id: m

        objectName: "tallMenu"
    }

    Instantiator {
        model: 40

        delegate: MenuItem {
            required property int index

            objectName: "row" + index
            text: "Row " + index
        }

        onObjectAdded: (index, object) => m.insertItem(index, object)
    }
}
"""


def test_a_menu_taller_than_the_window_scrolls_to_the_current_row(qtbot, quick_window,
                                                                  make_item, assert_quiet):
    from PySide6.QtCore import Qt

    # The window cannot be made shorter than 600 px; 40 rows are taller
    # than the window as it is.
    window = quick_window.window
    holder = make_item(TALL_MENU)
    _activate(qtbot, quick_window)
    menu = holder.property("menu")
    holder.setProperty("request", 1)
    qtbot.waitUntil(lambda: menu.property("opened") is True, timeout=2000)
    rows = menu.property("contentItem")
    assert menu.property("height") <= window.height() - 32 + 0.5
    assert menu.property("rowsHeight") > window.height()
    assert rows.property("interactive") is True
    assert rows.property("contentY") == pytest.approx(rows.property("originY"))
    _key(quick_window, Qt.Key.Key_End)
    assert menu.property("currentIndex") == 39
    last = _child(holder, "row39")
    top = last.property("y") - rows.property("contentY")
    assert top >= -0.5
    assert top + last.property("height") <= rows.property("height") + 0.5
    assert_quiet(quick_window)

def test_down_up_move_the_highlight_and_skip_sections(qtbot, quick_window, make_item,
                                                      assert_quiet):
    from PySide6.QtCore import Qt

    holder = make_item(MENU)
    _activate(qtbot, quick_window)
    menu = _open(qtbot, holder)
    _key(quick_window, Qt.Key.Key_Down)
    assert menu.property("currentIndex") == 1  # the section (0) is skipped
    _key(quick_window, Qt.Key.Key_Down)
    assert menu.property("currentIndex") == 2
    _key(quick_window, Qt.Key.Key_Down)  # separator and the disabled row are skipped
    assert menu.property("currentIndex") == 5
    _key(quick_window, Qt.Key.Key_Up)
    assert menu.property("currentIndex") == 2
    _key(quick_window, Qt.Key.Key_End)
    assert menu.property("currentIndex") == 6
    _key(quick_window, Qt.Key.Key_Home)
    assert menu.property("currentIndex") == 1
    assert _child(holder, "single").property("highlighted") is True
    assert_quiet(quick_window)


@pytest.mark.parametrize("key_name", ["Key_Return", "Key_Enter", "Key_Space"])
def test_return_triggers_the_highlighted_item_and_closes(qtbot, quick_window, make_item,
                                                         assert_quiet, key_name):
    from PySide6.QtCore import Qt

    holder = make_item(MENU)
    _activate(qtbot, quick_window)
    menu = _open(qtbot, holder)
    _key(quick_window, Qt.Key.Key_Down)
    _key(quick_window, Qt.Key.Key_Down)
    _key(quick_window, getattr(Qt.Key, key_name))
    assert (holder.property("triggered"), holder.property("lastTriggered")) == (1, "Double page")
    _closed(qtbot, menu)
    assert holder.property("triggered") == 1
    assert_quiet(quick_window)


def test_escape_and_outside_press_close_without_triggering(qtbot, quick_window, make_item,
                                                           assert_quiet):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    holder = make_item(MENU)
    _activate(qtbot, quick_window)
    menu = _open(qtbot, holder)
    _key(quick_window, Qt.Key.Key_Escape)
    _closed(qtbot, menu)
    _open(qtbot, holder)
    window = quick_window.window
    QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     QPoint(window.width() - 20, window.height() - 20))
    _closed(qtbot, menu)
    assert holder.property("triggered") == 0
    assert_quiet(quick_window)


def test_disabled_item_cannot_be_triggered_and_is_ink3(qtbot, quick_window, make_item,
                                                       named_items, assert_quiet):
    holder = make_item(MENU)
    menu = _open(qtbot, holder)
    reset = _child(holder, "reset")
    assert _hex(_one(named_items, reset, "menuText").property("color")) == INK3
    assert reset.property("opacity") == pytest.approx(1)
    _click(quick_window, reset)
    assert holder.property("triggered") == 0
    assert menu.property("opened") is True
    assert_quiet(quick_window)


def test_radio_and_toggle_items_show_their_state(qtbot, quick_window, make_item, named_items,
                                                 assert_quiet):
    holder = make_item(MENU)
    _open(qtbot, holder)
    single, double, auto = (_child(holder, n) for n in ("single", "double", "auto"))
    assert _one(named_items, single, "menuRadio").property("checked") is True
    assert _one(named_items, double, "menuRadio").property("checked") is False
    assert _one(named_items, single, "menuToggle").property("visible") is False
    toggle = _one(named_items, auto, "menuToggle")
    assert toggle.property("visible") is True
    assert toggle.property("checked") is True
    assert _one(named_items, auto, "menuRadio").property("visible") is False
    auto.setProperty("checked", False)
    assert toggle.property("checked") is False
    assert_quiet(quick_window)


def test_hint_is_shown_in_mono(qtbot, quick_window, make_item, named_items, assert_quiet):
    holder = make_item(MENU)
    _open(qtbot, holder)
    hint = _one(named_items, _child(holder, "single"), "menuHint")
    assert hint.property("visible") is True
    assert hint.property("text") == "1"
    assert hint.property("font").family() == "Geist Mono"
    assert _hex(hint.property("color")) == INK3
    assert _one(named_items, _child(holder, "remove"), "menuHint").property("visible") is False
    assert_quiet(quick_window)


def test_danger_item_is_red(qtbot, quick_window, make_item, named_items, assert_quiet):
    holder = make_item(MENU)
    _open(qtbot, holder)
    assert _hex(_one(named_items, _child(holder, "remove"), "menuText").property("color")) == RED
    assert _hex(_one(named_items, _child(holder, "single"), "menuText").property("color")) == INK
    assert_quiet(quick_window)


def test_items_are_named_for_assistive_tech(qtbot, quick_window, make_item, assert_quiet):
    holder = make_item(MENU)
    _open(qtbot, holder)
    single = _accessible(_child(holder, "single"))
    assert (single.property("name"), single.property("checkable"), single.property("checked")) == (
        "Single page", True, True)
    auto = _accessible(_child(holder, "auto"))
    assert (auto.property("checkable"), auto.property("checked")) == (True, True)
    remove = _accessible(_child(holder, "remove"))
    assert (remove.property("name"), remove.property("checkable")) == ("Remove from library", False)
    assert_quiet(quick_window)


def test_a_keyboard_opening_highlights_a_first_row_shown_only_sometimes(
        qtbot, quick_window, make_item, assert_quiet):
    # The row's `enabled` follows the same condition as its `visible`, not
    # `visible` itself, which reads false while the menu is closed.
    from PySide6.QtCore import Qt

    holder = make_item(FIRST_ROW)
    _activate(qtbot, quick_window)
    menu = holder.property("menu")
    for shown, index, name in ((True, 0, "first"), (False, 1, "second")):
        holder.setProperty("shown", shown)
        holder.setProperty("request", 1)
        qtbot.waitUntil(lambda: menu.property("opened") is True, timeout=2000)
        assert holder.property("chosen") == index
        assert menu.property("currentIndex") == index
        assert _child(holder, name).property("activeFocus") is True
        _key(quick_window, Qt.Key.Key_Escape)
        _closed(qtbot, menu)
    assert_quiet(quick_window)
