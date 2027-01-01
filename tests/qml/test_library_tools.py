"""The shelf's tools and menus: the header with the sort pill and the view
switch, the sort menu, the list view, and the card menu with its actions
and the focus afterwards."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from quick_fakes import count_new

from .test_shell_status import _bus, fake_shell  # noqa: F401  (fixture)

LIBRARY = [
    {"title": "Akira", "status": "plan"},
    {"title": "Berserk", "status": "reading",
     "sources": [{"source": "mangadex.org", "url": "https://mangadex.org/berserk"}]},
    {"title": "Claymore", "status": "completed"},
    {"title": "Dorohedoro", "status": "dropped"},
    {"title": "Eden", "status": "reading"},
]
SORT_LABELS = ["Title A–Z", "Last updated", "Recently added", "Chapter count", "Status"]
STATUS_LABELS = ["Reading", "Plan to read", "On hold", "Completed", "Dropped"]


def _chapters(*numbers):
    return [{"number": str(n), "title": "", "source": "mangadex.org", "source_url": "",
             "url": f"https://mangadex.org/chapter/{n}"} for n in numbers]


class Config:
    def __init__(self, values):
        self.values = values
        self.saves = 0

    def get(self, key, default=None):
        return self.values.get(key, default)

    def set(self, key, value):
        self.values[key] = value

    def save(self):
        self.saves += 1


class Worker:
    def __init__(self):
        self.checks = []

    def check_updates(self, manga, state, config, **options):
        self.checks.append(([m["title"] for m in manga], options))


@pytest.fixture
def tools(quick_services, tmp_path):
    """A LibraryViewModel over a small fake controller (a real State and
    event bus, a config that records saves), installed before the window
    loads."""
    from memanga.gui.events import EventBus
    from memanga.gui.quick.viewmodels.library import LibraryViewModel
    from memanga.state import State

    state = State(config_dir=tmp_path / "state")
    state.set_available_chapters("Berserk", _chapters(*range(1, 13)))
    for chapter in ("1", "2", "3"):
        state.mark_chapter_read("Berserk", chapter)
    state.set_reading_progress("Berserk", "3")
    count_new(state, "Berserk", 2)
    toasts = []
    controller = SimpleNamespace(
        config=Config({"manga": [dict(m) for m in LIBRARY]}), state=state, events=EventBus(),
        worker=Worker(), network=SimpleNamespace(is_online=True), closing=False,
        toast=lambda text, kind="info": toasts.append((text, kind)))
    quick_services.library.close()
    vm = LibraryViewModel(controller, quick_services.nav)
    quick_services.library = vm
    yield SimpleNamespace(vm=vm, controller=controller, toasts=toasts)
    vm.close()


@pytest.fixture
def page(qtbot, tools, quick_window, find):
    """The shown library page, laid out."""
    found = find(quick_window.window, "page_library")
    grid = find(found, "shelfGrid")
    qtbot.waitUntil(lambda: grid.property("width") > 0, timeout=2000)
    return found


def _activate(qtbot, quick_window):
    window = quick_window.window
    window.requestActivate()
    qtbot.waitUntil(window.isActive, timeout=2000)


def _scene(item, x=0.0, y=0.0):
    from PySide6.QtCore import QPointF

    return item.mapToScene(QPointF(x, y))


def _click(quick_window, item, x=None, y=None, button=None):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    x = item.property("width") / 2 if x is None else x
    y = item.property("height") / 2 if y is None else y
    QTest.mouseClick(quick_window.window, button or Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier, _scene(item, x, y).toPoint())


def _key(quick_window, key, modifier=None):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    QTest.keyClick(quick_window.window, key, modifier or Qt.KeyboardModifier.NoModifier)


def _one(named_items, item, name):
    (found,) = named_items(item, name)
    return found


def _accessible(item):
    for child in item.children():
        if child.metaObject().className().startswith("QQuickAccessibleAttached"):
            return child
    raise AssertionError("no Accessible attached object")


def _cards(named_items, page):
    return sorted(named_items(page, "shelfCard"), key=lambda c: c.property("index"))


def _rows(named_items, page):
    return sorted(named_items(page, "shelfRow"), key=lambda r: r.property("index"))


def _focused(quick_window):
    return quick_window.window.activeFocusItem()


def _hex(color):
    from PySide6.QtGui import QColor

    return color.name(QColor.NameFormat.HexRgb).lower()


def _right(item):
    return item.property("x") + item.property("width")


def _centre_y(item):
    return item.property("y") + item.property("height") / 2


class Menu:
    """A menu found by name with its rows (in the menu's list view)."""

    def __init__(self, page, name):
        from PySide6.QtCore import QObject

        self.menu = page.findChild(QObject, name)
        assert self.menu is not None, name
        self.list = self.menu.property("contentItem")

    @property
    def opened(self):
        return self.menu.property("opened")

    def rows(self, named_items, name):
        return sorted(named_items(self.list, name), key=lambda r: r.property("y"))

    def _shown_rows(self):
        content = self.list.property("contentItem")
        rows = [c for c in content.childItems()
                if c.property("visible") and c.property("height") > 0]
        return sorted(rows, key=lambda r: r.property("y"))

    def _laid_out(self):
        """Every row placed, one below the other, and the whole list shown."""
        bottom = 0.0
        for row in self._shown_rows():
            if abs(row.property("y") - bottom) > 0.5:
                return False
            bottom += row.property("height")
        return (bottom > 0
                and abs(self.list.property("contentHeight") - bottom) <= 0.5
                and self.list.property("height") >= bottom - 0.5)

    def describe(self, window):
        """The menu's state, for a wait that timed out."""
        rows = [(r.objectName(), r.property("y"), r.property("height"))
                for r in self._shown_rows()]
        focus = window.activeFocusItem() if window is not None else None
        return (f"opened={self.opened} visible={self.menu.property('visible')} "
                f"menuFocus={self.menu.property('activeFocus')} "
                f"focusItem={focus.objectName() if focus else None} "
                f"menuH={self.menu.property('height')} listH={self.list.property('height')} "
                f"contentH={self.list.property('contentHeight')} "
                f"contentY={self.list.property('contentY')} "
                f"originY={self.list.property('originY')} "
                f"current={self.menu.property('currentIndex')} rows={rows}")

    def wait_open(self, qtbot, window=None):
        """Waits until the menu is open (after its enter transition) and its
        list has placed its rows; a timeout reports the menu's state."""
        try:
            qtbot.waitUntil(lambda: self.opened and self._laid_out(), timeout=2000)
        except qtbot.TimeoutError:
            raise AssertionError(self.describe(window)) from None

    def shown(self):
        """Every row's object name, top to bottom, hidden rows left out
        (the separator and the section have none)."""
        return [r.objectName() for r in self._shown_rows()]


def _wait_closed(qtbot, menu, window=None):
    try:
        qtbot.waitUntil(lambda: not menu.opened, timeout=2000)
    except qtbot.TimeoutError:
        raise AssertionError(menu.describe(window)) from None


# 1
def _needed(header, find, page):
    heading = find(page, "shelfHeading")
    return (heading.property("implicitWidth") + 22 + header.property("chipsWidth") + 22
            + header.property("trailWidth"))


def test_header_one_row_when_everything_fits(page, quick_window, find, assert_quiet):
    header = find(page, "shelfHeader")
    heading = find(page, "shelfHeading")
    chips = find(page, "shelfChips")
    tools = find(page, "shelfTools")
    field = find(page, "shelfFilter")
    width = _needed(header, find, page)
    header.setProperty("width", width)
    assert header.property("oneRow") is True
    assert heading.property("x") < chips.property("x") < tools.property("x") < field.property("x")
    assert chips.property("x") == pytest.approx(heading.property("width") + 22, abs=0.51)
    # The rule counts the chips' own width; the row is that rounded up.
    assert tools.property("x") == pytest.approx(
        chips.property("x") + header.property("chipsWidth") + 22, abs=0.51)
    assert field.property("x") - _right(tools) == pytest.approx(12)
    assert _right(field) == pytest.approx(width)
    assert _centre_y(tools) == pytest.approx(_centre_y(field), abs=0.51)
    assert header.property("height") == pytest.approx(header.property("firstRowHeight"))
    assert_quiet(quick_window)


def test_header_moves_tools_and_filter_together(page, quick_window, find, assert_quiet):
    header = find(page, "shelfHeader")
    tools = find(page, "shelfTools")
    field = find(page, "shelfFilter")
    chips = find(page, "shelfChips")
    width = _needed(header, find, page) - 1
    header.setProperty("width", width)
    assert (header.property("oneRow"), header.property("chipsBeside")) == (False, True)
    assert tools.property("x") == 0
    assert _right(field) == pytest.approx(width)
    assert _centre_y(tools) == pytest.approx(_centre_y(field), abs=0.51)
    second_row = header.property("firstRowHeight") + 10
    assert min(tools.property("y"), field.property("y")) == pytest.approx(second_row, abs=0.51)
    assert header.property("height") == pytest.approx(
        second_row + header.property("trailHeight"))

    beside = (find(page, "shelfHeading").property("implicitWidth") + 22
              + header.property("chipsWidth"))
    header.setProperty("width", beside - 1)
    assert header.property("chipsBeside") is False
    assert min(tools.property("y"), field.property("y")) == pytest.approx(
        chips.property("y") + chips.property("height") + 10, abs=0.51)
    assert_quiet(quick_window)


def test_header_at_1100_follows_the_fit_rule(page, quick_window, find, assert_quiet):
    header = find(page, "shelfHeader")
    assert header.property("width") == pytest.approx(1034)
    fits = _needed(header, find, page) <= 1034
    assert header.property("oneRow") is fits
    assert _right(find(page, "shelfFilter")) == pytest.approx(1034)
    assert_quiet(quick_window)


# 2
def test_sort_pill_and_menu(qtbot, page, quick_window, tools, find, named_items, assert_quiet):
    pill = find(page, "sortPill")
    assert pill.property("text") == "Sort: Title A–Z"
    assert _accessible(pill).property("name") == "Sort by, Title A–Z"
    glyph = _one(named_items, pill, "buttonTrailingGlyph")
    assert glyph.property("visible") is True
    assert (pill.property("topPadding"), pill.property("leftPadding")) == (8, 14)
    assert pill.property("font").pixelSize() == 13
    assert _cards(named_items, page)[0].property("key") == "Akira"

    _click(quick_window, pill)
    menu = Menu(page, "sortMenu")
    menu.wait_open(qtbot, quick_window.window)
    assert menu.menu.property("parent") == pill
    assert menu.menu.property("y") == pytest.approx(pill.property("height") + 4, abs=0.51)
    rows = menu.rows(named_items, "sortChoice")
    assert [r.property("text") for r in rows] == SORT_LABELS
    assert [r.property("radio") for r in rows] == [True] * 5
    assert [r.property("checked") for r in rows] == [True, False, False, False, False]

    _click(quick_window, rows[4])
    _wait_closed(qtbot, menu, quick_window.window)
    assert tools.vm.property("sortBy") == "status"
    assert tools.controller.config.values["gui.sort_by"] == "status"
    assert pill.property("text") == "Sort: Status"
    qtbot.waitUntil(lambda: _cards(named_items, page)[0].property("key") == "Berserk",
                    timeout=2000)
    qtbot.waitUntil(lambda: pill.property("activeFocus") is True, timeout=2000)
    assert_quiet(quick_window)


def test_sort_menu_from_the_keyboard(qtbot, page, quick_window, tools, find, named_items,
                                     assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    pill = find(page, "sortPill")
    menu = Menu(page, "sortMenu")
    pill.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    _key(quick_window, Qt.Key.Key_Down)
    menu.wait_open(qtbot, quick_window.window)
    assert menu.menu.property("currentIndex") == 0
    _key(quick_window, Qt.Key.Key_Escape)
    _wait_closed(qtbot, menu, quick_window.window)
    assert tools.vm.property("sortBy") == "title"
    qtbot.waitUntil(lambda: pill.property("activeFocus") is True, timeout=2000)
    assert pill.property("visualFocus") is True

    _key(quick_window, Qt.Key.Key_Down)
    menu.wait_open(qtbot, quick_window.window)
    _key(quick_window, Qt.Key.Key_Down)
    assert menu.menu.property("currentIndex") == 1
    _key(quick_window, Qt.Key.Key_Return)
    _wait_closed(qtbot, menu, quick_window.window)
    assert tools.vm.property("sortBy") == "last_updated"
    qtbot.waitUntil(lambda: pill.property("visualFocus") is True, timeout=2000)
    assert_quiet(quick_window)


# 3
def test_view_switch(qtbot, page, quick_window, tools, find, named_items, assert_quiet):
    switch = find(page, "viewSwitch")
    segments = sorted(named_items(switch, "segment"), key=lambda s: s.property("x"))
    assert [_accessible(s).property("name") for s in segments] == ["Grid view", "List view"]
    assert _accessible(segments[0]).property("description") == "Current view"
    assert [_one(named_items, s, "segmentGlyph").property("name") for s in segments] == [
        "grid", "list"]
    grid = find(page, "shelfGrid")
    shelf_list = find(page, "shelfList")
    assert (grid.property("visible"), shelf_list.property("visible")) == (True, False)

    _click(quick_window, segments[1])
    assert tools.vm.property("viewMode") == "list"
    assert tools.controller.config.values["gui.view_mode"] == "list"
    assert (grid.property("visible"), shelf_list.property("visible")) == (False, True)
    assert len(_rows(named_items, page)) == 5

    _click(quick_window, segments[0])
    assert tools.vm.property("viewMode") == "grid"
    assert (grid.property("visible"), shelf_list.property("visible")) == (True, False)
    assert_quiet(quick_window)


# 4
def _list_view(qtbot, tools, named_items, page):
    tools.vm.setViewMode("list")
    rows = _rows(named_items, page)
    qtbot.waitUntil(lambda: all(_one(named_items, r, "shelfRowLoader").property("active")
                                for r in rows), timeout=2000)
    return rows


def test_list_rows(qtbot, page, quick_window, tools, named_items, assert_quiet):
    rows = _list_view(qtbot, tools, named_items, page)
    assert [r.property("title") for r in rows] == ["Akira", "Berserk", "Claymore", "Dorohedoro",
                                                   "Eden"]
    width = rows[0].property("width")
    assert width == pytest.approx(1034)
    assert [r.property("height") for r in rows] == [68] * 5
    assert [r.property("y") for r in rows] == [68 * i for i in range(5)]
    assert [_one(named_items, r, "shelfRowLine").property("visible") for r in rows] == [
        False, True, True, True, True]

    row = rows[1]  # Berserk: a source, 3 of 12 read, a badge
    cover = _one(named_items, row, "rowCover")
    assert (cover.property("x"), cover.property("width"), cover.property("height")) == (
        10, 34, 48)
    assert cover.property("radius") == 7
    title = _one(named_items, row, "rowTitle")
    assert (title.property("font").pixelSize(), title.property("font").weight()) == (14, 600)
    assert _one(named_items, row, "rowSource").property("text") == "mangadex.org"
    read = _one(named_items, row, "rowRead")
    status = _one(named_items, row, "rowStatus")
    badge_column = _one(named_items, row, "rowBadgeColumn")
    assert read.property("text") == "3/12 read"
    assert read.property("visible") is True
    assert badge_column.property("x") == pytest.approx(width - 10 - 44, abs=0.51)
    assert status.property("x") == pytest.approx(width - 10 - 44 - 14 - 110, abs=0.51)
    assert read.property("x") == pytest.approx(width - 10 - 44 - 14 - 110 - 18 - 110, abs=0.51)
    assert (read.property("width"), status.property("width")) == (110, 110)
    assert _one(named_items, row, "rowStatusLabel").property("text") == "Reading"
    assert _one(named_items, row, "rowBadge").property("text") == "2"
    text = _one(named_items, row, "rowText")
    assert text.property("x") == 10 + 34 + 14
    assert _accessible(row).property("name") == tools.vm.model.get(1)["a11yName"]
    assert_quiet(quick_window)


def test_list_row_without_a_source_says_so(qtbot, page, quick_window, tools, named_items,
                                           assert_quiet):
    row = _list_view(qtbot, tools, named_items, page)[0]  # Akira: no source
    source = _one(named_items, row, "rowSource")
    assert source.property("text") == "No source"
    assert source.property("tone") == "ink3"
    assert_quiet(quick_window)


def test_list_hides_the_read_column_below_640(quick_window, make_item, named_items,
                                              assert_quiet):
    row = make_item("""import QtQuick
import MeManga.Pages
import MeManga.Theme
ShelfRow { width: 639; height: 68; pal: Theme.palette; title: "Berserk"; readText: "3/12 read"
           statusLabel: "Reading" }""")
    read = _one(named_items, row, "rowRead")
    text = _one(named_items, row, "rowText")
    assert read.property("visible") is False
    assert _right(text) == pytest.approx(row.property("statusX") - 14, abs=0.51)
    row.setProperty("width", 640)
    assert read.property("visible") is True
    assert_quiet(quick_window)


def test_list_rows_open_and_move(qtbot, page, quick_window, tools, named_items, assert_quiet):
    from PySide6.QtCore import Qt

    nav = quick_window.services.nav
    rows = _list_view(qtbot, tools, named_items, page)
    _click(quick_window, rows[0])
    assert (nav.page, nav.mangaKey) == ("detail", "Akira")
    nav.go("library")
    qtbot.wait(20)
    _activate(qtbot, quick_window)
    rows[0].forceActiveFocus(Qt.FocusReason.TabFocusReason)

    def index_after(key):
        _key(quick_window, key)
        return _focused(quick_window).property("index")

    assert index_after(Qt.Key.Key_Up) == 0
    assert index_after(Qt.Key.Key_End) == 4
    assert index_after(Qt.Key.Key_Home) == 0
    assert index_after(Qt.Key.Key_Down) == 1
    assert index_after(Qt.Key.Key_Right) == 1  # Left and Right do nothing
    assert index_after(Qt.Key.Key_Left) == 1
    # Keyboard focus fills the row (dark theme: sunk); the others stay clear.
    assert _hex(_one(named_items, rows[1], "shelfRowFill").property("color")) == "#1c1915"
    assert _one(named_items, rows[3], "shelfRowFill").property("color").alpha() == 0
    _key(quick_window, Qt.Key.Key_Return)
    assert (nav.page, nav.mangaKey) == ("detail", "Berserk")
    assert_quiet(quick_window)


def test_list_row_space_and_menu_key(qtbot, page, quick_window, tools, named_items,
                                     assert_quiet):
    from PySide6.QtCore import Qt

    nav = quick_window.services.nav
    menu = Menu(page, "cardMenu")
    rows = _list_view(qtbot, tools, named_items, page)
    _activate(qtbot, quick_window)
    rows[1].forceActiveFocus(Qt.FocusReason.TabFocusReason)
    _key(quick_window, Qt.Key.Key_Menu)
    menu.wait_open(qtbot, quick_window.window)
    assert menu.menu.property("parent") == rows[1]
    assert menu.shown()[0] == "menuContinue"
    _key(quick_window, Qt.Key.Key_Escape)
    _wait_closed(qtbot, menu, quick_window.window)
    qtbot.waitUntil(lambda: rows[1].property("activeFocus") is True, timeout=2000)
    _key(quick_window, Qt.Key.Key_Space)
    assert (nav.page, nav.mangaKey) == ("detail", "Berserk")
    assert_quiet(quick_window)


# 5
def test_right_click_opens_the_card_menu_at_the_pointer(qtbot, page, quick_window, named_items,
                                                        assert_quiet):
    from PySide6.QtCore import Qt

    nav = quick_window.services.nav
    # Escape below needs the window to have keyboard focus.
    _activate(qtbot, quick_window)
    menu = Menu(page, "cardMenu")
    card = _cards(named_items, page)[1]  # Berserk: reading, at chapter 3
    _click(quick_window, card, 40, 50, Qt.MouseButton.RightButton)
    menu.wait_open(qtbot, quick_window.window)
    assert nav.page == "library"
    assert menu.menu.property("parent") == card
    assert menu.menu.property("x") == pytest.approx(40, abs=0.51)
    # A separator and "Remove from library…" end the menu.
    assert menu.shown() == [
        "menuContinue", "menuCheck", "menuDownloadAll", "", "",
        "menuStatus", "menuStatus", "menuStatus", "menuStatus", "menuStatus",
        "", "menuRemove"]
    remove = _one(named_items, menu.list, "menuRemove")
    assert (remove.property("text"), remove.property("danger")) == (
        "Remove from library…", True)
    assert _one(named_items, menu.list, "menuContinue").property("text") == "Continue Ch. 3"
    statuses = menu.rows(named_items, "menuStatus")
    assert [s.property("text") for s in statuses] == STATUS_LABELS
    assert [s.property("checked") for s in statuses] == [True, False, False, False, False]
    assert [s.property("radio") for s in statuses] == [True] * 5
    _key(quick_window, Qt.Key.Key_Escape)
    _wait_closed(qtbot, menu, quick_window.window)
    assert_quiet(quick_window)


@pytest.mark.parametrize("keys", ["menu", "shift+f10"])
def test_keys_open_the_card_menu(qtbot, page, quick_window, named_items, assert_quiet, keys):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    menu = Menu(page, "cardMenu")
    card = _cards(named_items, page)[0]  # Akira: plan to read, never opened
    card.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    _key(quick_window, Qt.Key.Key_F10)  # without Shift: nothing
    assert not menu.opened
    if keys == "menu":
        _key(quick_window, Qt.Key.Key_Menu)
    else:
        _key(quick_window, Qt.Key.Key_F10, Qt.KeyboardModifier.ShiftModifier)
    menu.wait_open(qtbot, quick_window.window)
    assert menu.menu.property("parent") == card
    assert "menuContinue" not in menu.shown()
    assert _focused(quick_window).objectName() == "menuCheck"
    statuses = menu.rows(named_items, "menuStatus")
    assert [s.property("checked") for s in statuses] == [False, True, False, False, False]
    _key(quick_window, Qt.Key.Key_Escape)
    _wait_closed(qtbot, menu, quick_window.window)
    qtbot.waitUntil(lambda: card.property("activeFocus") is True, timeout=2000)
    assert card.property("visualFocus") is True
    assert_quiet(quick_window)

@pytest.mark.parametrize("offline", [False, True])
def test_the_menu_key_highlights_continue_first(fake_shell, qtbot, page, quick_window,
                                                named_items, assert_quiet, offline):
    # "Continue" is the first row whenever the series has a reading
    # position, also offline, where "Check for updates" is off.
    from PySide6.QtCore import Qt

    if offline:
        fake_shell.controller.events.publish("network_offline", {})
        _bus(fake_shell)
    _activate(qtbot, quick_window)
    menu = Menu(page, "cardMenu")
    card = _cards(named_items, page)[1]  # Berserk: at chapter 3
    card.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    _key(quick_window, Qt.Key.Key_Menu)
    menu.wait_open(qtbot, quick_window.window)
    assert menu.shown()[0] == "menuContinue"
    assert menu.menu.property("currentIndex") == 0
    assert _focused(quick_window).objectName() == "menuContinue"
    assert _one(named_items, menu.list, "menuCheck").property("enabled") is (not offline)
    _key(quick_window, Qt.Key.Key_Escape)
    _wait_closed(qtbot, menu, quick_window.window)
    assert_quiet(quick_window)


def _signal_spy(obj, name):
    """A QSignalSpy on the signal ``name`` of ``obj`` (found by name: a QML
    signal's signature spells its types the engine's way).

    The wrapper of a QML type's meta-object is released at once. That
    meta-object is freed with the engine, while the binding keeps its
    wrapper by address: an item of a later test made at the same address
    would come back from childItems() as that QMetaObject (seen with newer
    PySide6)."""
    from PySide6.QtCore import QMetaMethod
    from PySide6.QtTest import QSignalSpy
    from shiboken6 import invalidate

    meta = obj.metaObject()
    try:
        (method,) = [meta.method(i) for i in range(meta.methodCount())
                     if meta.method(i).methodType() == QMetaMethod.MethodType.Signal
                     and meta.method(i).name().data().decode() == name]
    finally:
        invalidate(meta)
    spy = QSignalSpy(obj, method)
    assert spy.isValid(), name
    return spy


def _menu_shortcut(page):
    from PySide6.QtCore import QObject

    found = page.findChild(QObject, "shelfMenuShortcut")
    assert found is not None
    return found


@pytest.mark.parametrize("view", ["grid", "list"])
def test_shift_f10_opens_the_menu_once_through_its_shortcut(
        qtbot, page, quick_window, tools, find, named_items, assert_quiet, view):
    # On Windows the key reaches the window only while a shortcut for it is
    # enabled. The shortcut takes it: the view's own key handler (which
    # asks for the menu with menuRequested) never sees it.
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    menu = Menu(page, "cardMenu")
    shortcut = _menu_shortcut(page)
    if view == "list":
        items, shelf = _list_view(qtbot, tools, named_items, page), find(page, "shelfList")
    else:
        items, shelf = _cards(named_items, page), find(page, "shelfGrid")
    requested = _signal_spy(shelf, "menuRequested")
    opened = _signal_spy(menu.menu, "opened")
    items[1].forceActiveFocus(Qt.FocusReason.TabFocusReason)  # Berserk
    assert shortcut.property("enabled") is True
    _key(quick_window, Qt.Key.Key_F10, Qt.KeyboardModifier.ShiftModifier)
    menu.wait_open(qtbot, quick_window.window)
    assert (opened.count(), requested.count()) == (1, 0)
    assert menu.menu.property("parent") == items[1]
    assert _focused(quick_window).objectName() == "menuContinue"
    assert shortcut.property("enabled") is False  # the menu has the keys
    _key(quick_window, Qt.Key.Key_Escape)
    _wait_closed(qtbot, menu, quick_window.window)
    qtbot.waitUntil(lambda: items[1].property("activeFocus") is True, timeout=2000)
    assert opened.count() == 1
    assert_quiet(quick_window)


def test_shift_f10_is_off_in_the_filter_and_under_a_dialog(
        qtbot, page, quick_window, find, named_items, assert_quiet):
    from PySide6.QtCore import QCoreApplication, QEvent, Qt

    _activate(qtbot, quick_window)
    menu = Menu(page, "cardMenu")
    shortcut = _menu_shortcut(page)
    field = find(page, "shelfFilter")
    field.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    qtbot.waitUntil(lambda: field.property("activeFocus") is True, timeout=2000)
    assert shortcut.property("enabled") is False
    _key(quick_window, Qt.Key.Key_F10, Qt.KeyboardModifier.ShiftModifier)
    QCoreApplication.processEvents()
    assert menu.menu.property("visible") is False

    card = _cards(named_items, page)[0]
    card.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    assert shortcut.property("enabled") is True
    services = quick_window.services
    services.dialogs.confirm("Remove series?", "Downloaded chapters stay on disk.", "Remove")
    qtbot.waitUntil(lambda: shortcut.property("enabled") is False, timeout=2000)
    _key(quick_window, Qt.Key.Key_F10, Qt.KeyboardModifier.ShiftModifier)
    QCoreApplication.processEvents()
    assert menu.menu.property("visible") is False
    services.dialogs.close_all()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    QCoreApplication.processEvents()
    assert_quiet(quick_window)


def test_the_menu_height_follows_a_hidden_row(qtbot, page, quick_window, named_items,
                                              assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    menu = Menu(page, "cardMenu")
    cards = _cards(named_items, page)
    _click(quick_window, cards[1], 40, 50, Qt.MouseButton.RightButton)  # Berserk: Continue
    menu.wait_open(qtbot, quick_window.window)
    with_continue = menu.menu.property("rowsHeight")
    row = _one(named_items, menu.list, "menuContinue")
    continue_height = row.property("implicitHeight")
    assert menu.list.property("height") == pytest.approx(with_continue, abs=0.5)
    _key(quick_window, Qt.Key.Key_Escape)
    _wait_closed(qtbot, menu, quick_window.window)

    _click(quick_window, cards[0], 40, 50, Qt.MouseButton.RightButton)  # Akira: none
    menu.wait_open(qtbot, quick_window.window)
    assert "menuContinue" not in menu.shown()
    without = menu.menu.property("rowsHeight")
    assert with_continue - without == pytest.approx(continue_height, abs=0.5)
    assert menu.list.property("height") == pytest.approx(without, abs=0.5)
    assert_quiet(quick_window)

# 6
@pytest.mark.parametrize("name, options", [
    ("menuCheck", {"force": True}),
    ("menuDownloadAll", {"force": True, "queue_all": True, "from_chapter": 0.0}),
])
def test_menu_requests(qtbot, page, quick_window, tools, named_items, assert_quiet, name,
                       options):
    from PySide6.QtCore import Qt

    nav = quick_window.services.nav
    menu = Menu(page, "cardMenu")
    _click(quick_window, _cards(named_items, page)[1], 40, 50, Qt.MouseButton.RightButton)
    menu.wait_open(qtbot, quick_window.window)
    _click(quick_window, _one(named_items, menu.list, name))
    assert tools.controller.worker.checks == [(["Berserk"], options)]
    assert nav.page == "downloads"
    assert_quiet(quick_window)


def test_menu_continue_opens_the_series_without_the_chapter(qtbot, page, quick_window,
                                                            named_items, assert_quiet):
    from PySide6.QtCore import Qt

    nav = quick_window.services.nav
    menu = Menu(page, "cardMenu")
    _click(quick_window, _cards(named_items, page)[1], 40, 50, Qt.MouseButton.RightButton)
    menu.wait_open(qtbot, quick_window.window)
    _click(quick_window, _one(named_items, menu.list, "menuContinue"))
    # Chapter 3 is not on disk: the series page.
    assert (nav.page, nav.mangaKey) == ("detail", "Berserk")
    assert_quiet(quick_window)


def test_set_status_keeps_focus_on_the_card(qtbot, page, quick_window, tools, named_items,
                                            assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    menu = Menu(page, "cardMenu")
    cards = _cards(named_items, page)
    cards[0].forceActiveFocus(Qt.FocusReason.TabFocusReason)
    _key(quick_window, Qt.Key.Key_Menu)
    menu.wait_open(qtbot, quick_window.window)
    _click(quick_window, menu.rows(named_items, "menuStatus")[3])  # Completed
    _wait_closed(qtbot, menu, quick_window.window)
    assert tools.controller.config.values["manga"][0]["status"] == "completed"
    assert tools.controller.config.saves == 1
    card = _cards(named_items, page)[0]
    assert card.property("key") == "Akira"
    assert card.property("subLine") == "Completed"
    qtbot.waitUntil(lambda: _focused(quick_window).property("key") == "Akira", timeout=2000)
    assert _focused(quick_window).property("visualFocus") is True
    assert_quiet(quick_window)


def test_set_status_out_of_the_filter_moves_focus_to_the_first_card(
        qtbot, page, quick_window, tools, named_items, assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    tools.vm.setStatusFilter("reading")
    qtbot.waitUntil(lambda: [c.property("key") for c in _cards(named_items, page)] == [
        "Berserk", "Eden"], timeout=2000)
    menu = Menu(page, "cardMenu")
    _cards(named_items, page)[1].forceActiveFocus(Qt.FocusReason.TabFocusReason)
    _key(quick_window, Qt.Key.Key_Menu)
    menu.wait_open(qtbot, quick_window.window)
    _click(quick_window, menu.rows(named_items, "menuStatus")[4])  # Dropped
    _wait_closed(qtbot, menu, quick_window.window)
    qtbot.waitUntil(lambda: [c.property("key") for c in _cards(named_items, page)] == [
        "Berserk"], timeout=2000)
    qtbot.waitUntil(lambda: _focused(quick_window).property("key") == "Berserk", timeout=2000)
    assert_quiet(quick_window)


def test_set_status_of_the_last_shown_card_moves_focus_to_the_all_chip(
        qtbot, page, quick_window, tools, named_items, assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    tools.vm.setStatusFilter("plan")
    qtbot.waitUntil(lambda: [c.property("key") for c in _cards(named_items, page)] == [
        "Akira"], timeout=2000)
    menu = Menu(page, "cardMenu")
    _cards(named_items, page)[0].forceActiveFocus(Qt.FocusReason.TabFocusReason)
    _key(quick_window, Qt.Key.Key_Menu)
    menu.wait_open(qtbot, quick_window.window)
    _click(quick_window, menu.rows(named_items, "menuStatus")[0])  # Reading
    _wait_closed(qtbot, menu, quick_window.window)
    qtbot.waitUntil(lambda: _focused(quick_window).objectName() == "shelfChip", timeout=2000)
    assert _focused(quick_window).property("text") == "All"
    assert_quiet(quick_window)
