"""The reader's View button and menu, and the notice: the button's place
and colours, the sections per layout, the menu's place, choosing with the
pointer and the keyboard, Escape, the "First page alone" switch, "Reset
this series", and the notice over the bottom of the body."""

from __future__ import annotations

import pytest

from .reader_fakes import Readers
from .test_reader_strip import TITLE, _box, _focused, _item, _open

PROBE = """import QtQuick
import MeManga.Theme
Item {
    property string sunk2: Theme.palette.sunk2
    property string ink: Theme.palette.ink
    property string bg: Theme.palette.bg
    property string off: Theme.palette.off
    // The border of `target`, read here: Python has no converter for the
    // border group.
    property QtObject target: null
    property color targetBorder: target ? target.border.color : "transparent"
    property real targetBorderWidth: target ? target.border.width : -1
}
"""
DIRECTION = {"view_direction_rtl", "view_direction_ltr"}
FIT = {"view_fit_page", "view_fit_width", "view_fit_height", "view_fit_original"}
STRIP = {"view_strip_width_narrow", "view_strip_width_medium", "view_strip_width_wide",
         "view_strip_width_window", "view_page_gap_none", "view_page_gap_small"}
COMMANDS = {"view_use_default", "view_reset"}
SHOWN = {
    "continuous": (STRIP | COMMANDS, ["Strip width", "Page gap"]),
    "single": (DIRECTION | FIT | COMMANDS, ["Direction", "Fit"]),
    "double": (DIRECTION | FIT | {"view_cover_alone"} | COMMANDS,
               ["Direction", "Fit", "Spreads"]),
}


@pytest.fixture
def make_view(quick_services, tmp_path, monkeypatch):
    """make_view(mode): see ``reader_fakes.Readers``."""
    readers = Readers(quick_services, tmp_path, monkeypatch)
    yield readers.make
    readers.close()


def _hex(colour):
    return colour.name().lower()


def _click(window, item):
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtTest import QTest

    centre = QPointF(item.property("width") / 2, item.property("height") / 2)
    QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     item.mapToScene(centre).toPoint())


def _key(name):
    from PySide6.QtCore import Qt

    return getattr(Qt.Key, name)


def _press(window, key):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    QTest.keyClick(window, key, Qt.KeyboardModifier.NoModifier)


def _rows(menu):
    """The menu's rows, sections, gaps and separator, top to bottom."""
    content = menu.property("contentItem").property("contentItem")
    return sorted(content.childItems(), key=lambda item: item.property("y"))


def _row(menu, name):
    return next(row for row in _rows(menu) if row.objectName() == name)


def _opened(qtbot, quick_window, find):
    menu = find(quick_window.window, "viewMenu")
    qtbot.waitUntil(lambda: menu.property("opened") is True, timeout=2000)
    return menu


def _closed(qtbot, menu):
    qtbot.waitUntil(lambda: menu.property("visible") is False, timeout=2000)


def _escape(qtbot, quick_window, menu):
    """Escape closes the open menu and nothing else: the reader stays (an
    Escape the menu missed would go back and delete the page and menu)."""
    _press(quick_window.window, _key("Key_Escape"))
    assert quick_window.services.nav.property("page") == "reader"
    _closed(qtbot, menu)


def _active(qtbot, quick_window):
    window = quick_window.window
    window.requestActivate()
    qtbot.waitUntil(window.isActive, timeout=2000)
    return window


# 16
def test_the_view_button(qtbot, make_view, quick_window, find, make_item, assert_quiet):
    probe = make_item(PROBE)
    # Active, so Escape reaches the open menu (a macOS window is not
    # active by itself).
    _active(qtbot, quick_window)
    make_view("single")
    page, _strip = _open(qtbot, quick_window, find)
    view = find(page, "readerView")
    x, y, width, height = _box(view)
    # Before the zoom group, which is before the fullscreen button.
    assert x + width == pytest.approx(1100 - 14 - 34 - 6 - 104 - 10, abs=1)
    assert height == pytest.approx(29, abs=2)
    assert y + height / 2 == pytest.approx(53 / 2, abs=1)
    text = find(page, "viewText")
    fill = find(page, "viewFill")
    assert text.property("text") == "View"
    # The design's 56 px, the word whole.
    assert width == pytest.approx(56, abs=0.5)
    assert text.property("truncated") is False
    assert _hex(fill.property("color")) == probe.property("sunk2").lower()
    assert _hex(text.property("color")) == probe.property("ink").lower()
    _click(quick_window.window, view)
    menu = _opened(qtbot, quick_window, find)
    assert _hex(fill.property("color")) == probe.property("ink").lower()
    assert _hex(text.property("color")) == probe.property("bg").lower()
    _escape(qtbot, quick_window, menu)
    assert_quiet(quick_window)


# 17, 18
def test_the_sections_follow_the_layout_and_the_menu_sits_below_view(
        qtbot, make_view, quick_window, find, assert_quiet):
    _active(qtbot, quick_window)
    reader = make_view("continuous")
    page, _strip = _open(qtbot, quick_window, find)
    view = find(page, "readerView")
    for layout in ("continuous", "single", "double"):
        reader.vm.setLayout(layout)
        _click(quick_window.window, view)
        menu = _opened(qtbot, quick_window, find)
        rows = [row for row in _rows(menu) if row.property("visible")]
        names, titles = SHOWN[layout]
        assert {row.objectName() for row in rows if row.objectName().startswith("view_")} == names
        assert [row.property("text") for row in rows if row.objectName() == ""
                and row.property("text")] == titles
        assert menu.property("height") == pytest.approx(
            sum(row.property("height") for row in rows) + 16, abs=1)
        # Right edges aligned, 40 px below the button's top, inside the window.
        panel = _box(menu.property("background"))
        assert panel[2] == pytest.approx(264)
        assert panel[0] + panel[2] == pytest.approx(_box(view)[0] + _box(view)[2], abs=1)
        assert panel[1] == pytest.approx(_box(view)[1] + 40, abs=1)
        assert panel[1] + panel[3] <= 750
        _escape(qtbot, quick_window, menu)
    assert_quiet(quick_window)


# 19
def test_choosing_with_the_pointer_applies_and_leaves_focus_on_the_page(
        qtbot, make_view, quick_window, find, assert_quiet):
    window = _active(qtbot, quick_window)
    reader = make_view("single")
    page, strip = _open(qtbot, quick_window, find)
    _click(window, find(page, "readerView"))
    menu = _opened(qtbot, quick_window, find)
    _click(window, _row(menu, "view_fit_width"))
    _closed(qtbot, menu)
    assert reader.vm.property("fit") == "width"
    assert reader.config.entry(TITLE)["reader_fit"] == "width"
    qtbot.waitUntil(lambda: _item(strip, 0) is not None
                    and _item(strip, 0).property("width") == pytest.approx(1064), timeout=2000)
    assert _focused(quick_window) == "readerKeys"
    assert_quiet(quick_window)


# 20, 21
def test_the_menu_by_keyboard(qtbot, make_view, quick_window, find, assert_quiet):
    from PySide6.QtCore import QCoreApplication, QEvent, Qt
    from PySide6.QtGui import QKeyEvent

    window = _active(qtbot, quick_window)
    reader = make_view("double")
    vm = reader.vm
    page, _strip = _open(qtbot, quick_window, find)
    width = find(page, "readerView").property("width")
    qtbot.waitUntil(lambda: _focused(quick_window) == "readerKeys", timeout=2000)
    for _ in range(5):
        _press(window, _key("Key_Tab"))
    assert _focused(quick_window) == "readerView"
    view = find(page, "readerView")
    assert view.property("width") == pytest.approx(width)  # the ring adds nothing
    # An auto-repeated Return opens nothing; a press does.
    repeated = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier,
                         "\r", True)
    QCoreApplication.sendEvent(window, repeated)
    assert find(window, "viewMenu").property("visible") is False
    _press(window, _key("Key_Return"))
    menu = _opened(qtbot, quick_window, find)
    assert _focused(quick_window) == "view_direction_rtl"
    # Down visits the rows only, never a section title or a hidden row, and
    # stops at the last one (the series' stored layout can be reset).
    visited = [_focused(quick_window)]
    for _ in range(12):
        _press(window, _key("Key_Down"))
        if _focused(quick_window) != visited[-1]:
            visited.append(_focused(quick_window))
    assert visited == ["view_direction_rtl", "view_direction_ltr", "view_fit_page",
                       "view_fit_width", "view_fit_height", "view_fit_original",
                       "view_cover_alone", "view_use_default", "view_reset"]
    _press(window, _key("Key_Home"))
    assert _focused(quick_window) == "view_direction_rtl"
    _press(window, _key("Key_Down"))
    _press(window, _key("Key_Return"))
    _closed(qtbot, menu)
    assert vm.property("direction") == "ltr"
    assert _focused(quick_window) == "readerView"
    qtbot.waitUntil(lambda: view.property("visualFocus") is True, timeout=2000)
    # An arrow then reads: Right is forward from left to right.
    _press(window, _key("Key_Right"))
    assert vm.property("viewIndex") == 1
    # Escape closes only the menu.
    _press(window, _key("Key_Space"))
    menu = _opened(qtbot, quick_window, find)
    _press(window, _key("Key_Escape"))
    _closed(qtbot, menu)
    assert reader.nav.page == "reader"
    assert _focused(quick_window) == "readerView"
    assert_quiet(quick_window)


# 22
def test_first_page_alone_shows_and_changes_the_pairing(qtbot, make_view, quick_window, find,
                                                        named_items, assert_quiet):
    _active(qtbot, quick_window)
    reader = make_view("double")
    page, _strip = _open(qtbot, quick_window, find)
    view = find(page, "readerView")
    _click(quick_window.window, view)
    menu = _opened(qtbot, quick_window, find)
    row = _row(menu, "view_cover_alone")
    (toggle,) = named_items(row, "menuToggle")
    assert toggle.property("visible") is True and toggle.property("checked") is True
    _click(quick_window.window, row)
    _closed(qtbot, menu)
    assert reader.vm.property("coverAlone") is False
    assert reader.vm.page_window.views[:2] == [(0, 1), (2, 3)]
    _click(quick_window.window, view)
    menu = _opened(qtbot, quick_window, find)
    assert toggle.property("checked") is False
    _escape(qtbot, quick_window, menu)
    # Usable while the menu is closed too, where a keyboard opening
    # chooses the row to highlight.
    assert row.property("enabled") is True
    assert_quiet(quick_window)


# 23
def test_reset_is_enabled_only_with_a_series_value(qtbot, make_view, quick_window, find,
                                                   assert_quiet):
    _active(qtbot, quick_window)
    reader = make_view(None)
    page, _strip = _open(qtbot, quick_window, find)
    view = find(page, "readerView")
    _click(quick_window.window, view)
    menu = _opened(qtbot, quick_window, find)
    assert _row(menu, "view_reset").property("enabled") is False
    _click(quick_window.window, _row(menu, "view_strip_width_narrow"))
    _closed(qtbot, menu)
    assert reader.config.entry(TITLE)["reader_strip_width"] == "narrow"
    _click(quick_window.window, view)
    menu = _opened(qtbot, quick_window, find)
    reset = _row(menu, "view_reset")
    assert reset.property("enabled") is True
    _click(quick_window.window, reset)
    _closed(qtbot, menu)
    assert reader.vm.property("stripWidth") == "medium"
    assert "reader_strip_width" not in reader.config.entry(TITLE)
    assert reader.vm.property("noticeText") == "Reset to default"
    _click(quick_window.window, view)
    menu = _opened(qtbot, quick_window, find)
    assert _row(menu, "view_reset").property("enabled") is False
    _escape(qtbot, quick_window, menu)
    assert_quiet(quick_window)


# 24
def test_the_notice(qtbot, make_view, quick_window, find, make_item, assert_quiet):
    probe = make_item(PROBE)
    reader = make_view("single")
    page, _strip = _open(qtbot, quick_window, find)
    notice = find(page, "readerNotice")
    text = find(page, "readerNoticeText")
    # A paged chapter says which way it reads when it opens.
    qtbot.waitUntil(lambda: notice.property("visible") is True, timeout=2000)
    assert text.property("text") == "Right to left"
    reader.vm.setOption("direction", "ltr")
    assert text.property("text") == "Left to right"
    x, y, width, height = _box(notice)
    assert y + height == pytest.approx(704 - 24, abs=1)  # over the bottom bar
    assert x + width / 2 == pytest.approx(550, abs=1)
    assert height == pytest.approx(text.property("implicitHeight") + 14, abs=2)
    assert _hex(notice.property("color")) == probe.property("sunk2").lower()
    probe.setProperty("target", notice)
    assert _hex(probe.property("targetBorder")) == probe.property("off").lower()
    assert probe.property("targetBorderWidth") == pytest.approx(1)
    assert _hex(text.property("color")) == probe.property("ink").lower()
    # Its time is up: the timer's slot hides it.
    reader.vm.notice._on_timeout()
    assert notice.property("visible") is False
    assert_quiet(quick_window)
