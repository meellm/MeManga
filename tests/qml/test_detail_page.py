"""The series page: the two columns, the cover and the read button, the
title, the status pills, the progress card with its read bar and facts,
and the way back to the library."""

from __future__ import annotations

import pytest

from .series_fakes import chapters, install
from .test_library_shelf import _accessible

LIBRARY = [
    {"title": "Berserk", "status": "reading", "author": "Kentaro Miura",
     "sources": [{"source": "mangadex.org", "url": "https://mangadex.org/berserk"}]},
]


@pytest.fixture
def series(quick_services, tmp_path):
    from memanga.state import State

    state = State(config_dir=tmp_path / "state")
    state.set_available_chapters("Berserk", chapters(*range(1, 87)))
    for n in range(1, 13):
        state.mark_chapter_read("Berserk", str(n))
    state.set_new_chapters("Berserk", 3)
    state.set_reading_progress("Berserk", "12")
    state.add_downloaded_chapter("Berserk", "12")
    made = install(quick_services, state, LIBRARY)
    yield made
    made.vm.close()


@pytest.fixture
def page(qtbot, series, quick_window, find):
    """The series page of Berserk, shown and laid out."""
    series.nav.openDetail("Berserk")
    slot = find(quick_window.window, "slot_detail")
    qtbot.waitUntil(lambda: slot.property("item") is not None, timeout=2000)
    found = find(quick_window.window, "page_detail")
    main = find(found, "detailMain")
    qtbot.waitUntil(lambda: main.property("width") > 0, timeout=2000)
    return found


def _scene_x(item):
    from PySide6.QtCore import QPointF

    return item.mapToScene(QPointF(0, 0)).x()


def _click(quick_window, item):
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtTest import QTest

    centre = item.mapToScene(QPointF(item.property("width") / 2, item.property("height") / 2))
    QTest.mouseClick(quick_window.window, Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier, centre.toPoint())


def _activate(qtbot, quick_window):
    window = quick_window.window
    window.requestActivate()
    qtbot.waitUntil(window.isActive, timeout=2000)


def _resize(qtbot, quick_window, width, height=750):
    window = quick_window.window
    window.resize(width, height)
    qtbot.waitUntil(lambda: window.contentItem().width() == pytest.approx(width), timeout=2000)


def _one(named_items, item, name):
    (found,) = named_items(item, name)
    return found


def _pills(named_items, page):
    keys = ("reading", "plan", "on-hold", "completed", "dropped")
    return {key: _one(named_items, page, "statusPill_" + key) for key in keys}


# 25
def test_two_columns_at_1100(page, quick_window, find, assert_quiet):
    cover = find(page, "detailCover")
    main = find(page, "detailMain")
    assert _scene_x(cover) == pytest.approx(33, abs=1)
    assert cover.property("width") == pytest.approx(250, abs=1)
    assert _scene_x(main) == pytest.approx(319, abs=1)
    assert main.property("width") == pytest.approx(748, abs=1)
    assert_quiet(quick_window)


def test_two_columns_at_900(qtbot, page, quick_window, find, assert_quiet):
    _resize(qtbot, quick_window, 900)
    main = find(page, "detailMain")
    # 900 less twice the 27 px page padding (3 %) is 846: left 250, gap 36,
    # the right column 560 at x 27 + 286.
    qtbot.waitUntil(lambda: main.property("width") == pytest.approx(560, abs=1), timeout=2000)
    assert find(page, "detailCover").property("width") == pytest.approx(250, abs=1)
    assert _scene_x(main) == pytest.approx(313, abs=1)
    assert_quiet(quick_window)


# 26
def test_cover_is_two_by_three(page, quick_window, find, assert_quiet):
    cover = find(page, "detailCover")
    assert (cover.property("width"), cover.property("height")) == (250, 375)
    assert cover.property("radius") == 18
    assert_quiet(quick_window)


# 27
def test_read_button(page, quick_window, series, find, assert_quiet):
    button = find(page, "readButton")
    assert button.property("text") == "Resume Ch. 12"
    assert button.property("width") == find(page, "detailCover").property("width")
    _click(quick_window, button)
    nav = series.nav
    assert (nav.page, nav.mangaKey, nav.chapter) == ("reader", "Berserk", "12")
    assert_quiet(quick_window)



def test_remove_says_which_series_it_removes(page, quick_window, find, assert_quiet):
    remove = find(page, "detailRemove")
    assert remove.property("text") == "Remove"
    assert _accessible(remove).property("description") == (
        "Remove Berserk from the library (asks first)")
    assert_quiet(quick_window)

# 28
def test_title_size_follows_the_window(qtbot, page, quick_window, find, assert_quiet):
    title = find(page, "detailTitle")
    assert title.property("text") == "Berserk"
    font = title.property("font")
    # 61.6 px with a letter spacing: the nearest whole size (S08).
    # QFont keeps the spacing in 1/64 steps.
    assert (font.pixelSize(), font.letterSpacing()) == (62, pytest.approx(-1.2, abs=1 / 64))
    assert title.property("lineHeight") == 62
    _resize(qtbot, quick_window, 900)
    qtbot.waitUntil(lambda: title.property("font").pixelSize() == 50, timeout=2000)
    assert find(page, "detailAuthor").property("text") == "By Kentaro Miura"
    assert_quiet(quick_window)


# 29
def test_status_pills(page, quick_window, series, named_items, assert_quiet):
    pills = _pills(named_items, page)
    assert [p.property("selected") for p in pills.values()] == [True, False, False, False,
                                                                 False]
    assert [p.property("text") for p in pills.values()] == [
        "Reading", "Plan to read", "On hold", "Completed", "Dropped"]
    widths = [p.property("width") for p in pills.values()]
    assert pills["reading"].property("height") == pytest.approx(31, abs=2)
    _click(quick_window, pills["completed"])
    assert series.controller.config.entry("Berserk")["status"] == "completed"
    assert series.toasts == [("Status: Completed", "info")]
    assert [p.property("selected") for p in pills.values()] == [False, False, False, True,
                                                                 False]
    assert [p.property("width") for p in pills.values()] == widths
    assert_quiet(quick_window)


# 30
def test_read_bar_segments(page, quick_window, find, named_items, assert_quiet):
    bar = find(page, "readBar")
    assert (bar.property("width"), bar.property("height")) == (704, 8)
    read = _one(named_items, bar, "readSegment")
    new = _one(named_items, bar, "newSegment")
    assert read.property("width") == 98
    assert (new.property("x"), new.property("width")) == (100, 25)
    assert new.property("visible") is True
    assert find(page, "readPercent").property("text") == "14%"
    assert find(page, "readCount").property("text") == "of 86 chapters read"
    assert find(page, "readNumber").property("text") == "12"
    assert_quiet(quick_window)


@pytest.mark.parametrize("read, new, widths", [
    (0.5, 0, (352, 0)),
    (0.5, 1 / 704, (352, 6)),
    (1.0, 0, (704, 0)),
])
def test_read_bar_edges(quick_window, make_item, named_items, assert_quiet, read, new, widths):
    bar = make_item(f"""import QtQuick
import MeManga.Pages
ReadBar {{ width: 704; readFraction: {read}; newFraction: {new} }}""")
    segment = _one(named_items, bar, "readSegment")
    extra = _one(named_items, bar, "newSegment")
    assert (segment.property("width"), extra.property("width")) == widths
    assert extra.property("visible") is (widths[1] > 0)
    if read == 1.0:
        # A full bar is rounded at both ends: nothing is cut off.
        (fill,) = segment.childItems()
        assert fill.property("width") == 704
    assert_quiet(quick_window)


# 31
def test_facts_in_three_cells(page, quick_window, find, named_items, assert_quiet):
    grid = find(page, "factsGrid")
    cells = [_one(named_items, grid, f"fact_{i}") for i in range(3)]
    assert [c.property("width") for c in cells] == [pytest.approx(220)] * 3
    assert [_scene_x(c) for c in cells] == [pytest.approx(x, abs=1) for x in (341, 583, 825)]
    values = [_one(named_items, c, "factValue").property("text") for c in cells]
    assert values == ["74 unread", "1 on this device", "Not checked yet"]
    assert _one(named_items, cells[0], "factLabel").property("text") == "Latest: Chapter 86"
    # The device label names what a look at the folders found; this fake
    # controller runs no look, so the label stays empty and keeps its line.
    assert _one(named_items, cells[1], "factLabel").property("text") == ""
    assert_quiet(quick_window)


def test_facts_in_two_columns_when_narrow(quick_window, make_item, named_items, assert_quiet):
    grid = make_item("""import QtQuick
import MeManga.Pages
import MeManga.Theme
FactsGrid {
    width: 330
    pal: Theme.palette
    facts: [{ value: "a", label: "b" }, { value: "c", label: "" }, { value: "e", label: "f" }]
}""")
    cells = [_one(named_items, grid, f"fact_{i}") for i in range(3)]
    assert grid.property("columns") == 2
    assert [c.property("x") for c in cells] == [0, pytest.approx(176), 0]
    assert cells[2].property("y") == pytest.approx(cells[0].property("height") + 12)
    # An empty label keeps its line.
    assert cells[1].property("height") == cells[0].property("height")
    assert_quiet(quick_window)


def test_facts_wrap_and_rows_take_the_tallest_cell(quick_window, make_item, named_items,
                                                  assert_quiet):
    # The progress card's content at 900 x 600: 516 px, three cells.
    grid = make_item("""import QtQuick
import MeManga.Pages
import MeManga.Theme
FactsGrid {
    width: 516
    pal: Theme.palette
    checkable: true
    facts: [{ value: "74 unread", label: "of 86" },
            { value: "Latest: Chapter 300, 12 minutes ago", label: "MangaDex" },
            { value: "Not checked yet", label: "Last checked" },
            { value: "1 on this device", label: "EPUB" }]
}""")
    cells = [_one(named_items, grid, f"fact_{i}") for i in range(4)]
    assert grid.property("columns") == 3
    latest = _one(named_items, cells[1], "factValue")
    assert latest.property("lineCount") == 2
    texts = [_one(named_items, c, n) for c in cells for n in ("factValue", "factLabel")]
    assert not [t.property("text") for t in texts if t.property("truncated")]
    tallest = max(c.property("height") for c in cells[:3])
    assert tallest == pytest.approx(cells[1].property("height"))
    assert [c.property("y") for c in cells[:3]] == [0, 0, 0]
    assert cells[3].property("y") == pytest.approx(tallest + 12)
    assert grid.property("height") == pytest.approx(tallest + 12 + cells[3].property("height"))
    assert_quiet(quick_window)


def test_no_fact_is_cut_at_900(qtbot, page, quick_window, find, named_items, assert_quiet):
    _resize(qtbot, quick_window, 900, 600)
    grid = find(page, "factsGrid")
    qtbot.waitUntil(lambda: grid.property("width") == pytest.approx(516, abs=1), timeout=2000)
    texts = named_items(grid, "factValue") + named_items(grid, "factLabel")
    assert texts and not [t.property("text") for t in texts if t.property("truncated")]
    assert_quiet(quick_window)


# 32
def test_back_link_and_shortcut(qtbot, page, quick_window, series, find, assert_quiet):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    nav = series.nav
    link = find(page, "backLink")
    assert link.property("text") == "Library"
    serial = nav.serial
    _click(quick_window, link)
    assert (nav.page, nav.serial) == ("library", serial + 1)
    nav.openDetail("Berserk")
    _activate(qtbot, quick_window)
    serial = nav.serial
    QTest.keyClick(quick_window.window, Qt.Key.Key_Left, Qt.KeyboardModifier.AltModifier)
    assert (nav.page, nav.serial) == ("library", serial + 1)
    assert_quiet(quick_window)


def test_back_link_metrics(page, quick_window, find, named_items, assert_quiet):
    link = find(page, "backLink")
    text = _one(named_items, link, "buttonText")
    # The link's own 2 px padding above and below does not count.
    assert link.property("y") == 2
    assert text.property("leftPadding") == 18
    assert _scene_x(link) + 18 == pytest.approx(33 + 12 + 6, abs=1)
    assert find(page, "backRow").property("height") == link.property("height") - 4 + 22
    assert_quiet(quick_window)


def _scene_y(item):
    from PySide6.QtCore import QPointF

    return item.mapToScene(QPointF(0, 0)).y()


def test_the_top_follows_the_prototype(page, quick_window, find, named_items, assert_quiet):
    """The prototype at 1100 x 750: line-height 1 for the title and the
    progress number (a box of the CSS height, the text centred in it)."""
    cover = find(page, "detailCover")
    box = find(page, "detailTitleBox")
    title = find(page, "detailTitle")
    assert _scene_y(cover) == pytest.approx(107, abs=1)
    assert _scene_y(box) == pytest.approx(107, abs=1)
    assert box.property("height") == pytest.approx(62)
    assert title.property("lineCount") == 1
    centre = title.property("y") + title.property("height") / 2
    assert centre == pytest.approx(31, abs=1)
    author = find(page, "detailAuthor")
    pills = find(page, "statusPills")
    assert _scene_y(author) == pytest.approx(107 + 62 + 8, abs=1)
    assert _scene_y(pills) == pytest.approx(
        _scene_y(author) + author.property("height") + 18, abs=1)
    card = find(page, "progressCard")
    assert _scene_y(card) == pytest.approx(_scene_y(pills) + pills.property("height") + 22,
                                           abs=1)
    assert card.property("height") == pytest.approx(160, abs=2)
    assert _scene_y(find(page, "readBar")) - _scene_y(card) == pytest.approx(80, abs=1)
    assert _scene_y(find(page, "factsGrid")) - _scene_y(card) == pytest.approx(104, abs=1)
    number = find(page, "readNumber")
    assert number.property("y") + number.property("height") / 2 == pytest.approx(23, abs=1)
    options = find(page, "optionCards")
    assert _scene_y(options) == pytest.approx(_scene_y(card) + card.property("height") + 14,
                                              abs=1)
    # "Check now" fits beside its label: the last cell is no taller.
    grid = find(page, "factsGrid")
    cells = [_one(named_items, grid, f"fact_{i}") for i in range(3)]
    assert cells[2].property("height") == pytest.approx(cells[0].property("height"))
    # A Repeater delegate: found in the visual tree, not by findChild.
    link = _one(named_items, grid, "checkNow")
    label = _one(named_items, cells[2], "factLabel")
    assert link.property("x") == pytest.approx(label.property("width") + 6)
    assert (_scene_y(link) + link.property("baselineOffset")
            == pytest.approx(_scene_y(label) + label.property("baselineOffset"), abs=1))
    assert_quiet(quick_window)


def test_the_column_is_1208_wide_at_1600(qtbot, page, quick_window, find, assert_quiet):
    _resize(qtbot, quick_window, 1600, 900)
    main = find(page, "detailMain")
    cover = find(page, "detailCover")
    qtbot.waitUntil(lambda: _scene_x(cover) == pytest.approx(196, abs=1), timeout=2000)
    assert _scene_x(main) + main.property("width") == pytest.approx(1404, abs=1)
    assert_quiet(quick_window)


def test_a_link_too_wide_for_its_cell_takes_its_own_line(quick_window, make_item, named_items,
                                                         assert_quiet):
    grid = make_item("""import QtQuick
import MeManga.Pages
import MeManga.Theme
FactsGrid {
    width: 150
    pal: Theme.palette
    checkable: true
    facts: [{ value: "Not checked yet", label: "Last checked by hand" }]
}""")
    (cell,) = [_one(named_items, grid, "fact_0")]
    link = _one(named_items, cell, "checkNow")
    label = _one(named_items, cell, "factLabel")
    assert link.property("x") == 0
    assert link.property("y") == pytest.approx(label.property("y") + label.property("height") + 2)
    assert cell.property("height") == pytest.approx(link.property("y") + link.property("height"))
    assert grid.property("height") == pytest.approx(cell.property("height"))
    assert_quiet(quick_window)


# 33
def test_keyboard_opening_focuses_the_read_button(qtbot, series, quick_window, named_items,
                                                  assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    # Keyboard focus on the filled library's "All" chip (a Repeater
    # delegate, so looked up among the items).
    content = quick_window.window.contentItem()
    qtbot.waitUntil(lambda: len(named_items(content, "shelfChip")) > 0, timeout=2000)
    start = min(named_items(content, "shelfChip"), key=lambda chip: chip.property("x"))
    qtbot.waitUntil(lambda: start.property("width") > 0, timeout=2000)
    assert start.property("text") == "All"
    start.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    series.nav.openDetail("Berserk")
    qtbot.waitUntil(
        lambda: quick_window.window.activeFocusItem().objectName() == "readButton",
        timeout=2000)
    assert quick_window.window.activeFocusItem().property("visualFocus") is True
    assert_quiet(quick_window)


def test_a_missing_series_returns_to_the_library(qtbot, series, quick_window, assert_quiet):
    series.nav.openDetail("Nobody")
    assert series.nav.page == "library"
    assert_quiet(quick_window)
