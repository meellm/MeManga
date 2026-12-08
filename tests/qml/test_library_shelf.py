"""The library shelf: header chips and filter, the card grid's maths, the
cards, keys, lazy card content and the empty states."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

STATUSES = {"Akira": "reading", "Berserk": "reading", "Claymore": "reading",
            "Dorohedoro": "plan", "Eden": "plan", "Fire Punch": "paused",
            "Gantz": "completed", "Helck": "dropped"}
SHORT = [{"title": title, "status": status} for title, status in STATUSES.items()]
LONG = [{"title": f"Series {i:03d}", "status": "reading"} for i in range(200)]


def _chapters(*numbers):
    return [{"number": str(n), "title": "", "source": "mangadex.org", "source_url": "",
             "url": f"https://mangadex.org/chapter/{n}"} for n in numbers]


@pytest.fixture
def library_data():
    return SHORT


@pytest.fixture
def shelf(quick_services, tmp_path, library_data):
    """A LibraryViewModel over a small fake controller (a real State and
    event bus), installed before the window loads."""
    from memanga.gui.events import EventBus
    from memanga.gui.quick.viewmodels.library import LibraryViewModel
    from memanga.state import State

    class Config:
        def __init__(self, values):
            self.values = values

        def get(self, key, default=None):
            return self.values.get(key, default)

    state = State(config_dir=tmp_path / "state")
    state.set_available_chapters("Akira", _chapters(*range(1, 13)))
    for chapter in ("1", "2", "3"):
        state.mark_chapter_read("Akira", chapter)
    state.set_reading_progress("Akira", "3")
    state.set_new_chapters("Akira", 2)
    state.set_new_chapters("Berserk", 5)
    controller = SimpleNamespace(config=Config({"manga": [dict(m) for m in library_data]}),
                                 state=state, events=EventBus())
    quick_services.library.close()
    vm = LibraryViewModel(controller, quick_services.nav)
    quick_services.library = vm
    yield vm
    vm.close()


@pytest.fixture
def page(qtbot, shelf, quick_window, find):
    """The shown library page, laid out."""
    found = find(quick_window.window, "page_library")
    grid = find(found, "shelfGrid")
    qtbot.waitUntil(lambda: grid.property("width") > 0, timeout=2000)
    return found


def _resize(qtbot, quick_window, width, height=750):
    window = quick_window.window
    window.resize(width, height)
    qtbot.waitUntil(lambda: window.contentItem().width() == pytest.approx(width), timeout=2000)


def _activate(qtbot, quick_window):
    window = quick_window.window
    window.requestActivate()
    qtbot.waitUntil(window.isActive, timeout=2000)


def _scene(item, x=0.0, y=0.0):
    from PySide6.QtCore import QPointF

    return item.mapToScene(QPointF(x, y))


def _click(quick_window, item):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    centre = _scene(item, item.property("width") / 2, item.property("height") / 2)
    QTest.mouseClick(quick_window.window, Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier, centre.toPoint())


def _key(quick_window, key, modifier=None):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    QTest.keyClick(quick_window.window, key, modifier or Qt.KeyboardModifier.NoModifier)


def _type(quick_window, text):
    """Types lower-case ``text`` into the focused item. (PySide 6.8 binds
    QTest.keyClicks for widgets only; keyClick on a window with a Qt.Key
    sends the key's character as the event text.)"""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    for char in text:
        assert "a" <= char <= "z", char
        QTest.keyClick(quick_window.window, Qt.Key(ord(char.upper())))


def _accessible(item):
    for child in item.children():
        if child.metaObject().className().startswith("QQuickAccessibleAttached"):
            return child
    raise AssertionError("no Accessible attached object")


def _one(named_items, item, name):
    (found,) = named_items(item, name)
    return found


def _cards(named_items, page):
    return sorted(named_items(page, "shelfCard"), key=lambda c: c.property("index"))


def _chips(named_items, page):
    return sorted(named_items(page, "shelfChip"), key=lambda c: (c.property("y"), c.property("x")))


def _titles(named_items, page):
    return [c.property("title") for c in _cards(named_items, page) if c.property("visible")]


def _focused(quick_window):
    return quick_window.window.activeFocusItem()


# 1
def test_page_loads_with_the_shelf_heading(page, quick_window, find, assert_quiet):
    heading = find(page, "shelfHeading")
    assert heading.property("text") == "Shelf"
    assert heading.property("font").pixelSize() == pytest.approx(30, abs=0.51)
    assert _scene(heading).x() == pytest.approx(33, abs=0.51)
    assert find(page, "pageColumn").property("y") == 14
    assert_quiet(quick_window)


# 2
def test_chips_filter_the_grid(qtbot, page, quick_window, named_items, assert_quiet):
    chips = _chips(named_items, page)
    assert [(c.property("text"), c.property("count"), c.property("selected")) for c in chips] == [
        ("All", "8", True), ("Reading", "3", False), ("Plan to read", "2", False),
        ("On hold", "1", False), ("Completed", "1", False), ("Dropped", "1", False)]
    assert all(c.property("flat") for c in chips)
    assert [chips[0].property(p) for p in ("topPadding", "bottomPadding", "leftPadding",
                                           "rightPadding")] == [6, 6, 12, 12]
    _click(quick_window, chips[1])
    assert chips[1].property("selected") is True
    assert chips[0].property("selected") is False
    qtbot.waitUntil(lambda: len(_cards(named_items, page)) == 3, timeout=2000)
    assert _titles(named_items, page) == ["Akira", "Berserk", "Claymore"]
    assert_quiet(quick_window)


# 3 and 4
@pytest.mark.parametrize(("window_width", "content", "columns", "cell"),
                         [(1100, 1034, 6, 155), (900, 846, 5, 153)])
def test_grid_maths(qtbot, page, quick_window, find, named_items, assert_quiet,
                    window_width, content, columns, cell):
    _resize(qtbot, quick_window, window_width)
    grid = find(page, "shelfGrid")
    qtbot.waitUntil(lambda: grid.property("width") == pytest.approx(content), timeout=2000)
    cover = int(cell * 1.5 + 0.5)  # JavaScript's Math.round
    assert (grid.property("columns"), grid.property("cellWidth")) == (columns, cell)
    assert grid.property("coverHeight") == cover
    assert grid.property("cardHeight") == cover + 45
    cards = _cards(named_items, page)
    assert cards[0].property("x") == 0
    last = cards[columns - 1]
    assert last.property("x") + last.property("width") == pytest.approx(content, abs=0.51)
    assert cards[columns].property("y") == grid.property("cardHeight") + 26
    assert cards[columns].property("x") == 0
    assert_quiet(quick_window)


def test_grid_at_1100_matches_the_reference(page, find):
    grid = find(page, "shelfGrid")
    assert (grid.property("cellWidth"), grid.property("coverHeight"),
            grid.property("cardHeight")) == (155, 233, 278)


# 5
FONT_PROBE = """
import QtQuick
import MeManga.Theme
Item {
    readonly property string sample: "The Ancient Magus Bride Vol 12"
    readonly property real narrow: low.implicitWidth
    readonly property real middle: mid.implicitWidth
    readonly property real wide: high.implicitWidth
    Text { id: low; text: parent.sample; font: Theme.sans(%s, %s) }
    Text { id: mid; text: parent.sample; font: Theme.sans(%s, %s) }
    Text { id: high; text: parent.sample; font: Theme.sans(%s, %s) }
}
"""


@pytest.mark.parametrize(("sizes", "weight", "name"), [
    ((13, 13.5, 14), "Font.DemiBold", "shelfTitle"),
    ((11, 11.5, 12), "Font.Normal", "shelfSubLine"),
])
def test_card_texts_use_the_fractional_size(page, quick_window, make_item, named_items,
                                            assert_quiet, sizes, weight, name):
    probe = make_item(FONT_PROBE % tuple(v for size in sizes for v in (size, weight)))
    narrow, middle, wide = (probe.property(p) for p in ("narrow", "middle", "wide"))
    assert narrow < middle < wide
    # The card's label carries the fractional size: the whole pixel size
    # below it, its advances stretched by the fraction.
    font = _one(named_items, _cards(named_items, page)[0], name).property("font")
    low, mid, _high = sizes
    assert font.pixelSize() == low
    assert font.letterSpacing() == pytest.approx(100 * mid / low)
    assert_quiet(quick_window)


def test_card_layout(page, quick_window, named_items, assert_quiet):
    from PySide6.QtGui import QFont

    card = _cards(named_items, page)[0]  # Akira: 3 of 12 read
    cover = _one(named_items, card, "shelfCover")
    title = _one(named_items, card, "shelfTitle")
    meta = _one(named_items, card, "shelfMeta")
    dot = _one(named_items, card, "shelfDot")
    sub = _one(named_items, card, "shelfSubLine")
    assert cover.property("radius") == 12
    assert (cover.property("width"), cover.property("height")) == (155, 233)
    assert title.property("y") == 233 + 9
    assert (title.property("height"), title.property("text")) == (18, "Akira")
    assert meta.property("y") == title.property("y") + 18 + 3
    assert meta.property("height") == 15
    assert (dot.property("width"), dot.property("height")) == (6, 6)
    assert sub.property("text") == "Reading · Ch. 3"
    title_font = title.property("font")
    assert title_font.pixelSize() == 13
    assert title_font.weight() == QFont.Weight.DemiBold
    assert title_font.letterSpacing() == pytest.approx(100 * 13.5 / 13)
    sub_font = sub.property("font")
    assert sub_font.pixelSize() == 11
    assert sub_font.letterSpacing() == pytest.approx(100 * 11.5 / 11)
    progress = _one(named_items, card, "shelfProgress")
    fill = _one(named_items, card, "shelfProgressFill")
    assert progress.property("visible") is True
    assert progress.property("height") == 3
    assert progress.property("x") == 10
    assert progress.property("width") == 155 - 20
    assert progress.property("y") + 3 == 233 - 10
    assert fill.property("width") == pytest.approx(0.25 * (155 - 20), abs=1.0)
    assert_quiet(quick_window)


def test_progress_line_hidden_without_a_chapter_list(page, quick_window, named_items,
                                                     assert_quiet):
    card = _cards(named_items, page)[1]  # Berserk: no chapter list
    assert _one(named_items, card, "shelfProgress").property("visible") is False
    assert_quiet(quick_window)


# 6
def test_badges(page, quick_window, named_items, assert_quiet):
    cards = _cards(named_items, page)
    badges = [_one(named_items, card, "shelfBadge") for card in cards[:3]]
    assert [b.property("text") for b in badges] == ["2", "New", ""]
    assert badges[2].property("visible") is False
    cover = _one(named_items, cards[0], "shelfCover")
    badge = badges[0]
    right = _scene(badge, badge.property("width")).x()
    assert right == pytest.approx(_scene(cover, cover.property("width")).x() + 6, abs=0.51)
    assert _scene(badge).y() == pytest.approx(_scene(cover).y() - 6, abs=0.51)
    assert badge.property("height") == 22
    assert_quiet(quick_window)


# 7
def test_filter_field_no_matches_and_clear(qtbot, page, quick_window, shelf, find, named_items,
                                           assert_quiet):
    _activate(qtbot, quick_window)
    field = find(page, "shelfFilter")
    field.forceActiveFocus()
    _type(quick_window, "gan")
    assert shelf.property("query") == "gan"
    assert len(_titles(named_items, page)) == 8
    shelf._on_filter_timeout()
    qtbot.waitUntil(lambda: _titles(named_items, page) == ["Gantz"], timeout=2000)

    _type(quick_window, "zzz")
    shelf._on_filter_timeout()
    block = find(page, "shelfNoMatches")
    assert block.property("visible") is True
    assert find(page, "shelfGrid").property("visible") is False
    assert find(page, "shelfNoMatchesRow").property("y") == 48
    assert find(page, "shelfNoMatchesText").property("text") == "Nothing on the shelf matches."
    clear = find(page, "shelfClearFilters")
    assert clear.property("text") == "Clear filters"
    _click(quick_window, clear)
    assert block.property("visible") is False
    assert field.property("text") == ""
    assert shelf.property("query") == ""
    qtbot.waitUntil(lambda: len(_titles(named_items, page)) == 8, timeout=2000)
    assert_quiet(quick_window)


# 8
def test_ctrl_f_focuses_the_filter(qtbot, page, quick_window, find, assert_quiet):
    from PySide6.QtCore import QCoreApplication, QEvent, Qt

    field = find(page, "shelfFilter")
    services = quick_window.services
    _activate(qtbot, quick_window)
    services.dialogs.confirm("Remove series?", "Downloaded chapters stay on disk.", "Remove")
    _key(quick_window, Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)
    assert field.property("activeFocus") is False
    services.dialogs.close_all()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    QCoreApplication.processEvents()
    _activate(qtbot, quick_window)
    _key(quick_window, Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)
    assert field.property("activeFocus") is True
    assert_quiet(quick_window)


# 9
def test_cards_open_the_detail_page(qtbot, page, quick_window, named_items, assert_quiet):
    from PySide6.QtCore import Qt

    nav = quick_window.services.nav
    cards = _cards(named_items, page)
    _click(quick_window, cards[2])
    assert (nav.page, nav.mangaKey) == ("detail", "Claymore")
    _activate(qtbot, quick_window)
    for key, index in ((Qt.Key.Key_Return, 0), (Qt.Key.Key_Space, 4), (Qt.Key.Key_Enter, 7)):
        nav.go("library")
        # The page host's focus hand-over runs from the event loop.
        qtbot.wait(20)
        cards[index].forceActiveFocus(Qt.FocusReason.TabFocusReason)
        _key(quick_window, key)
        assert (nav.page, nav.mangaKey) == ("detail", cards[index].property("title"))
        qtbot.wait(20)
    assert_quiet(quick_window)


# 10
def test_arrow_keys_move_between_cards(qtbot, page, quick_window, named_items, assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    cards = _cards(named_items, page)
    cards[0].forceActiveFocus(Qt.FocusReason.TabFocusReason)

    def index_after(key):
        _key(quick_window, key)
        return _focused(quick_window).property("index")

    assert index_after(Qt.Key.Key_Left) == 0  # no wrap
    assert index_after(Qt.Key.Key_Up) == 0
    assert index_after(Qt.Key.Key_Right) == 1
    assert index_after(Qt.Key.Key_Down) == 7  # by 6 columns
    assert index_after(Qt.Key.Key_Down) == 7
    assert index_after(Qt.Key.Key_Right) == 7
    assert index_after(Qt.Key.Key_Home) == 0
    assert index_after(Qt.Key.Key_End) == 7
    assert index_after(Qt.Key.Key_Up) == 1
    assert _focused(quick_window).property("visualFocus") is True
    assert_quiet(quick_window)


def test_hover_lifts_the_card(qtbot, page, quick_window, named_items, assert_quiet):
    from PySide6.QtTest import QTest

    card = _cards(named_items, page)[0]
    content = _one(named_items, card, "shelfCover")
    resting = _scene(content).y()
    QTest.mouseMove(quick_window.window,
                    _scene(card, card.property("width") / 2, 40).toPoint())
    qtbot.waitUntil(lambda: _scene(content).y() == pytest.approx(resting - 4), timeout=2000)
    assert_quiet(quick_window)


# 11
def _loaded(named_items, card):
    return _one(named_items, card, "shelfCardLoader").property("active")


def _beyond_band(grid, card):
    """The card's top is more than 600 px below the viewport."""
    bottom = grid.property("viewTop") + grid.property("viewHeight")
    return card.property("y") > bottom + 600


@pytest.mark.parametrize("library_data", [LONG])
def test_first_show_builds_only_cards_near_the_viewport(qtbot, page, quick_window, find,
                                                        named_items, assert_quiet):
    grid = find(page, "shelfGrid")
    cards = _cards(named_items, page)
    assert len(cards) == 200
    qtbot.waitUntil(lambda: any(_loaded(named_items, c) for c in cards), timeout=2000)
    qtbot.wait(50)
    active = sum(_loaded(named_items, c) for c in cards)
    assert 18 <= active <= 36
    assert not any(_loaded(named_items, c) for c in cards if _beyond_band(grid, c))
    assert_quiet(quick_window)


@pytest.mark.parametrize("library_data", [LONG])
def test_scrolling_builds_more_cards_and_keeps_them(qtbot, page, quick_window, find,
                                                    named_items, assert_quiet):
    grid = find(page, "shelfGrid")
    scroller = find(page, "pageScroller")
    cards = _cards(named_items, page)
    qtbot.waitUntil(lambda: any(_loaded(named_items, c) for c in cards), timeout=2000)
    first_unloaded = next(i for i, c in enumerate(cards) if not _loaded(named_items, c))

    scroller.setProperty("contentY", 3000)
    qtbot.waitUntil(lambda: _loaded(named_items, cards[first_unloaded]), timeout=2000)
    now_loaded = [i for i, c in enumerate(cards) if _loaded(named_items, c)]
    assert not any(_loaded(named_items, c) for c in cards if _beyond_band(grid, c))
    assert not _loaded(named_items, cards[-1])

    scroller.setProperty("contentY", 0)
    qtbot.wait(20)
    assert [i for i, c in enumerate(cards) if _loaded(named_items, c)] == now_loaded
    assert_quiet(quick_window)


@pytest.mark.parametrize("library_data", [LONG])
def test_resize_does_not_build_everything(qtbot, page, quick_window, named_items,
                                          assert_quiet):
    cards = _cards(named_items, page)
    qtbot.waitUntil(lambda: any(_loaded(named_items, c) for c in cards), timeout=2000)
    for width in (900, 1100):
        _resize(qtbot, quick_window, width)
        qtbot.wait(50)
        assert sum(_loaded(named_items, c) for c in cards) < 60
    assert_quiet(quick_window)


# 12
def test_header_on_one_row_at_1100(page, quick_window, find, assert_quiet):
    header = find(page, "shelfHeader")
    field = find(page, "shelfFilter")
    heading = find(page, "shelfHeading")
    chips = find(page, "shelfChips")
    assert header.property("oneRow") is True
    assert field.property("width") == 200
    assert field.property("x") + 200 == pytest.approx(1034, abs=0.51)
    assert chips.property("x") == pytest.approx(heading.property("width") + 22, abs=0.51)
    assert field.property("y") < heading.property("y") + heading.property("height")
    assert header.property("height") == pytest.approx(header.property("firstRowHeight"))
    assert_quiet(quick_window)


def test_header_wraps_the_filter_then_the_chips(page, quick_window, find, assert_quiet):
    header = find(page, "shelfHeader")
    field = find(page, "shelfFilter")
    heading = find(page, "shelfHeading")
    chips = find(page, "shelfChips")
    beside = heading.property("implicitWidth") + 22 + header.property("chipsWidth")

    header.setProperty("width", beside + 22 + 200 - 1)
    assert (header.property("oneRow"), header.property("chipsBeside")) == (False, True)
    assert field.property("x") == 0
    assert field.property("y") == pytest.approx(header.property("firstRowHeight") + 10)

    header.setProperty("width", beside - 1)
    assert header.property("chipsBeside") is False
    assert (chips.property("x"), chips.property("y")) == (
        0, pytest.approx(heading.property("height") + 10))
    assert field.property("y") == pytest.approx(chips.property("y") + chips.property("height")
                                                + 10)
    assert header.property("height") == pytest.approx(field.property("y")
                                                      + field.property("height"))
    assert_quiet(quick_window)


# 13
@pytest.mark.parametrize("library_data", [[]])
def test_an_empty_library_shows_the_interim_text(page, quick_window, find, named_items,
                                                 assert_quiet):
    empty = find(page, "shelfEmpty")
    assert empty.property("visible") is True
    assert empty.property("text") == "Your shelf is empty. Use Add manga to start."
    assert empty.property("topPadding") == 48
    assert find(page, "shelfGrid").property("visible") is False
    assert find(page, "shelfNoMatches").property("visible") is False
    assert _cards(named_items, page) == []
    assert_quiet(quick_window)


# 14
def test_accessible_names(page, quick_window, shelf, named_items, assert_quiet):
    chips = _chips(named_items, page)
    assert _accessible(chips[1]).property("name") == "Reading, 3 series"
    cards = _cards(named_items, page)
    model = shelf.model
    for i, card in enumerate(cards):
        assert _accessible(card).property("name") == model.get(i)["a11yName"]
    assert _accessible(cards[0]).property("name") == (
        "Akira, Reading, read 3 of 12 chapters, 2 new")
    assert _accessible(cards[0]).property("description") == "Opens the series"
    assert_quiet(quick_window)
