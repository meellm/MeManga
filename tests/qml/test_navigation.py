"""The page host: one page per destination, built on first visit, global
shortcuts and the keyboard focus following into a new page."""

from __future__ import annotations

import pytest

SLOTS = ("library", "detail", "search", "downloads", "sources", "settings", "notifications")
TITLES = {"search": "Search", "downloads": "Downloads", "sources": "Sources",
          "settings": "Settings", "notifications": "Notifications"}
# The pages named by their heading (the library is the shelf, detail the
# series page).
HEADINGS = {"search": "searchHeading", "downloads": "downloadsHeading",
            "sources": "sourcesHeading", "settings": "settingsHeading",
            "notifications": "notificationsHeading"}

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


def _slot(quick_window, find, page):
    return find(quick_window.window, f"slot_{page}")


def _in_slot(slot, name):
    """``name`` under ``slot``. Looked up on the slot's wrapper, which the
    test keeps: PySide ties the result to the wrapper it was called on."""
    from PySide6.QtCore import QObject

    found = slot.findChild(QObject, name)
    assert found is not None, f"no {name!r} under {slot.objectName()}"
    return found


def _open(nav, page):
    if page == "detail":
        nav.openDetail("berserk")
    else:
        nav.go(page)


def _activate(qtbot, quick_window):
    window = quick_window.window
    window.requestActivate()
    qtbot.waitUntil(window.isActive, timeout=2000)


def _key(quick_window, key, modifier=None):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    QTest.keyClick(quick_window.window, key, modifier or Qt.KeyboardModifier.NoModifier)


def _ctrl(quick_window, key):
    from PySide6.QtCore import Qt

    _key(quick_window, key, Qt.KeyboardModifier.ControlModifier)


def _click(quick_window, item):
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtTest import QTest

    centre = item.mapToScene(QPointF(item.property("width") / 2, item.property("height") / 2))
    QTest.mouseClick(quick_window.window, Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier, centre.toPoint())


def _laid_out(qtbot, item):
    qtbot.waitUntil(lambda: item.property("width") > 0 and item.property("visible") is True,
                    timeout=2000)


def _focus_in(quick_window, slot_name, name=None):
    """Whether the window's focus item is inside the slot (and called
    ``name`` when given)."""
    item = quick_window.window.activeFocusItem()
    if item is None or (name is not None and item.objectName() != name):
        return False
    parent = item
    while parent is not None:
        if parent.objectName() == slot_name:
            return True
        parent = parent.parentItem()
    return False


def test_only_the_library_page_is_built_at_start(quick_window, find, assert_quiet):
    built = {page: _slot(quick_window, find, page).property("item") is not None
             for page in SLOTS}
    assert built == {page: page == "library" for page in SLOTS}
    assert_quiet(quick_window)


def test_a_page_is_built_on_first_visit_and_kept(quick_window, find, assert_quiet):
    nav = quick_window.services.nav
    slot = _slot(quick_window, find, "search")
    nav.go("search")
    assert slot.property("visible") is True
    slot.property("item").setProperty("visitMark", 7)
    nav.go("library")
    assert slot.property("visible") is False
    assert slot.property("enabled") is False
    page = slot.property("item")
    assert page is not None and page.property("visitMark") == 7
    nav.go("search")
    assert slot.property("item").property("visitMark") == 7
    assert_quiet(quick_window)


@pytest.mark.parametrize("page", SLOTS)
def test_each_destination_shows_its_page(qtbot, quick_window, find, page, assert_quiet):
    nav = quick_window.services.nav
    nav.go("search")
    _open(nav, page)
    slots = {p: _slot(quick_window, find, p) for p in SLOTS}
    assert {p: s.property("visible") for p, s in slots.items()} == {
        p: p == page for p in SLOTS}
    slot = slots[page]
    assert slot.property("item").objectName() == f"page_{page}"
    if page in HEADINGS:
        heading = _in_slot(slot, HEADINGS[page])
        assert heading.property("text") == TITLES[page]
        _laid_out(qtbot, heading)
    elif page == "detail":
        # No series behind the services: the page without data.
        button = _in_slot(slot, "readButton")
        assert button.property("text") == "Start reading"
        _laid_out(qtbot, button)
    else:
        # The services' library is empty: the first-launch screen.
        title = _in_slot(slot, "firstLaunchTitle")
        assert title.property("text") == "Your shelf is empty."
        _laid_out(qtbot, title)
    assert_quiet(quick_window)


def test_reader_is_built_for_each_visit(qtbot, quick_window, find, assert_quiet):
    nav = quick_window.services.nav
    nav.openReader("berserk", "12")
    assert [p for p in SLOTS if _slot(quick_window, find, p).property("visible")] == []
    reader = _slot(quick_window, find, "reader")
    assert reader.property("visible") is True
    assert reader.property("item").objectName() == "page_reader"
    # No series behind the services: the reader says so.
    message = _in_slot(reader, "readerMessage")
    assert message.property("text") == "This series is not in the library."
    _laid_out(qtbot, message)
    nav.go("library")
    assert reader.property("visible") is False
    assert reader.property("item") is None
    assert_quiet(quick_window)


def test_detail_keeps_the_library_tab_selected(quick_window, named_items, find, assert_quiet):
    quick_window.services.nav.openDetail("berserk")
    tabs = named_items(find(quick_window.window, "tabBar"), "tab")
    assert [t.property("page") for t in tabs if t.property("selected")] == ["library"]
    assert_quiet(quick_window)


def test_back_link_on_detail_returns_to_the_library(qtbot, quick_window, find,
                                                    assert_quiet):
    nav = quick_window.services.nav
    nav.openDetail("berserk")
    slot = _slot(quick_window, find, "detail")
    back = _in_slot(slot, "backLink")
    _laid_out(qtbot, back)
    assert back.property("text") == "Library"
    _click(quick_window, back)
    assert nav.page == "library"
    assert_quiet(quick_window)


def test_shortcuts_change_pages(qtbot, quick_window, make_item, assert_quiet):
    from PySide6.QtCore import Qt

    counter = make_item(ADD_COUNTER)
    _activate(qtbot, quick_window)
    nav = quick_window.services.nav
    for key, page in ((Qt.Key.Key_2, "search"), (Qt.Key.Key_3, "downloads"),
                      (Qt.Key.Key_4, "sources"), (Qt.Key.Key_5, "settings"),
                      (Qt.Key.Key_1, "library"), (Qt.Key.Key_K, "search")):
        _ctrl(quick_window, key)
        assert nav.page == page, key
    nav.openSettings("kindle")
    nav.go("library")
    _ctrl(quick_window, Qt.Key.Key_Comma)
    assert (nav.page, nav.settingsTab) == ("settings", "kindle")
    _ctrl(quick_window, Qt.Key.Key_N)
    assert counter.property("adds") == 1
    assert nav.page == "settings"
    assert quick_window.services.dialogs.kind == "add"
    assert_quiet(quick_window)


def test_back_shortcut_only_where_back_exists(qtbot, quick_window, assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    nav = quick_window.services.nav
    nav.openDetail("berserk")
    _key(quick_window, Qt.Key.Key_Left, Qt.KeyboardModifier.AltModifier)
    assert nav.page == "library"
    nav.go("notifications")
    _ctrl(quick_window, Qt.Key.Key_BracketLeft)
    assert nav.page == "library"
    nav.go("search")
    serial = nav.serial
    _key(quick_window, Qt.Key.Key_Left, Qt.KeyboardModifier.AltModifier)
    _ctrl(quick_window, Qt.Key.Key_BracketLeft)
    assert (nav.page, nav.serial) == ("search", serial)
    assert_quiet(quick_window)


def test_the_mouse_back_button_goes_back_where_back_exists(qtbot, quick_window, find,
                                                           assert_quiet):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    def back_button():
        QTest.mouseClick(quick_window.window, Qt.MouseButton.BackButton,
                         Qt.KeyboardModifier.NoModifier, QPoint(550, 400))

    _activate(qtbot, quick_window)
    nav = quick_window.services.nav
    nav.openDetail("berserk")
    # Over the series page, not over a control of the window's own.
    _laid_out(qtbot, _in_slot(_slot(quick_window, find, "detail"), "backLink"))
    back_button()
    assert nav.page == "library"
    nav.go("notifications")
    back_button()
    assert nav.page == "library"
    nav.go("search")
    serial = nav.serial
    back_button()
    assert (nav.page, nav.serial) == ("search", serial)
    assert_quiet(quick_window)


def test_shortcuts_are_off_while_a_dialog_is_open(qtbot, quick_window, assert_quiet):
    from PySide6.QtCore import QCoreApplication, QEvent, Qt

    _activate(qtbot, quick_window)
    services = quick_window.services
    services.dialogs.confirm("Remove series?", "Downloaded chapters stay on disk.", "Remove")
    _ctrl(quick_window, Qt.Key.Key_2)
    assert services.nav.page == "library"
    services.dialogs.close_all()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    QCoreApplication.processEvents()
    _activate(qtbot, quick_window)
    _ctrl(quick_window, Qt.Key.Key_2)
    assert services.nav.page == "search"
    assert_quiet(quick_window)


def test_focus_follows_into_the_new_page_when_it_was_in_the_old_one(
        qtbot, quick_window, find, assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    nav = quick_window.services.nav
    nav.openDetail("berserk")
    detail = _slot(quick_window, find, "detail")
    back = _in_slot(detail, "backLink")
    _laid_out(qtbot, back)
    back.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    _key(quick_window, Qt.Key.Key_Return)
    assert nav.page == "library"
    # The empty library's first control: the first-launch "Add manga".
    qtbot.waitUntil(lambda: _focus_in(quick_window, "slot_library", "firstLaunchButton"),
                    timeout=2000)
    assert quick_window.window.activeFocusItem().property("text") == "Add manga"
    assert quick_window.window.activeFocusItem().property("visualFocus") is True

    nav.go("notifications")
    notifications = _slot(quick_window, find, "notifications")
    qtbot.waitUntil(lambda: _focus_in(quick_window, "slot_notifications", "backButton"),
                    timeout=2000)
    assert _in_slot(notifications, "backButton").property("visualFocus") is True

    # The series page's first stop is its read button.
    nav.openDetail("berserk")
    qtbot.waitUntil(lambda: _focus_in(quick_window, "slot_detail", "readButton"),
                    timeout=2000)
    read = _in_slot(detail, "readButton")
    assert read.property("visualFocus") is True
    ring = _in_slot(read, "focusRing")
    assert ring.property("visible") is True
    assert_quiet(quick_window)


def test_focus_stays_on_the_tab_after_a_tab_click(qtbot, quick_window, find, named_items,
                                                  assert_quiet):
    _activate(qtbot, quick_window)
    nav = quick_window.services.nav
    tabs = sorted(named_items(find(quick_window.window, "tabBar"), "tab"),
                  key=lambda t: t.property("x"))
    _click(quick_window, tabs[1])
    assert nav.page == "search"
    qtbot.wait(0)
    assert tabs[1].property("activeFocus") is True
    assert _focus_in(quick_window, "slot_search") is False
    assert_quiet(quick_window)


def test_pointer_driven_change_gives_no_ring(qtbot, quick_window, find, assert_quiet):
    _activate(qtbot, quick_window)
    nav = quick_window.services.nav
    nav.openDetail("berserk")
    back = _in_slot(_slot(quick_window, find, "detail"), "backLink")
    _laid_out(qtbot, back)
    _click(quick_window, back)
    assert nav.page == "library"
    qtbot.waitUntil(lambda: _focus_in(quick_window, "slot_library", "firstLaunchButton"),
                    timeout=2000)
    assert quick_window.window.activeFocusItem().property("visualFocus") is False
    nav.go("notifications")
    qtbot.waitUntil(lambda: _focus_in(quick_window, "slot_notifications", "backButton"),
                    timeout=2000)
    button = _in_slot(_slot(quick_window, find, "notifications"), "backButton")
    assert button.property("visualFocus") is False
    assert_quiet(quick_window)


def test_two_quick_changes_hand_focus_to_the_last_page(qtbot, quick_window, find,
                                                       assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    nav = quick_window.services.nav
    nav.go("notifications")
    back = _in_slot(_slot(quick_window, find, "notifications"), "backButton")
    _laid_out(qtbot, back)
    back.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    nav.openDetail("berserk")
    nav.go("settings")
    # The settings page's first focus: the rail's current tab.
    qtbot.waitUntil(lambda: _focus_in(quick_window, "slot_settings", "settingsTab_general"),
                    timeout=2000)
    assert _focus_in(quick_window, "slot_detail") is False
    assert_quiet(quick_window)


def test_page_keys_on_the_title_bar_scroll_the_page(qtbot, quick_window, find, named_items,
                                                    make_item, assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    slot = _slot(quick_window, find, "library")
    body = _in_slot(slot, "pageColumn")
    scroller = _in_slot(slot, "pageScroller")
    filler = make_item("import QtQuick\nRectangle { width: 10; height: 3000 }")
    filler.setParentItem(body)
    qtbot.waitUntil(lambda: scroller.property("maxContentY") > 1000, timeout=2000)

    tabs = sorted(named_items(find(quick_window.window, "tabBar"), "tab"),
                  key=lambda t: t.property("x"))
    tabs[0].forceActiveFocus(Qt.FocusReason.TabFocusReason)
    step = scroller.property("height") * 0.85
    _key(quick_window, Qt.Key.Key_PageDown)
    assert scroller.property("contentY") == pytest.approx(step)
    _key(quick_window, Qt.Key.Key_End)
    assert scroller.property("contentY") == pytest.approx(scroller.property("maxContentY"))
    _key(quick_window, Qt.Key.Key_PageUp)
    assert scroller.property("contentY") == pytest.approx(
        scroller.property("maxContentY") - step)
    _key(quick_window, Qt.Key.Key_Home)
    assert scroller.property("contentY") == pytest.approx(0)
    assert tabs[0].property("activeFocus") is True
    assert quick_window.services.nav.page == "library"
    assert_quiet(quick_window)


def test_page_widths(qtbot, quick_window, find, assert_quiet):
    nav = quick_window.services.nav
    widths = {}
    for page in ("library", "search", "sources"):
        nav.go(page)
        column = _in_slot(_slot(quick_window, find, page), "pageColumn")
        qtbot.waitUntil(lambda: column.property("width") > 0, timeout=2000)
        widths[page] = column.property("width")
    # Window 1100: page padding 33 px each side leaves 1034.
    assert widths["search"] == pytest.approx(920)
    assert widths["sources"] == pytest.approx(1034)
    assert widths["library"] == pytest.approx(1034)
    assert_quiet(quick_window)
