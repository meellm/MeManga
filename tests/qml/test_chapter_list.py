"""The series page's chapter list: the collapsed and full lists, the list
window inside the page's scroller, the row anatomy and kinds, opening a
chapter, the keyboard, the sort menu, the footer and an empty series."""

from __future__ import annotations

import math

import pytest

from .series_fakes import chapters, install
from .test_library_tools import Menu, _wait_closed

LIBRARY = [
    {"title": "Berserk", "status": "reading",
     "sources": [{"source": "mangadex.org", "url": "https://mangadex.org/berserk"}]},
]
PITCH = 58


@pytest.fixture
def count():
    """How many chapters Berserk has."""
    return 40


@pytest.fixture
def online():
    """Whether the page reads chapters online (a fake seam)."""
    return False


@pytest.fixture
def series(quick_services, tmp_path, count, online):
    """Berserk: the newest chapter on disk and unread, the one before it
    being read (current), the third read, the rest not downloaded."""
    from memanga.gui.quick.seams.read_online import FakeReadOnline
    from memanga.state import State

    state = State(config_dir=tmp_path / "state")
    entries = chapters(*range(1, count + 1))
    if count:
        entries[-1]["date"] = "2026-12-01"
        newest = count
        for n in (newest, newest - 1, newest - 2):
            state.add_downloaded_chapter("Berserk", str(n))
        state.mark_chapter_read("Berserk", str(newest - 2))
        state.set_reading_progress("Berserk", str(newest - 1))
    state.set_available_chapters("Berserk", entries)
    made = install(quick_services, state, LIBRARY,
                   read_online=FakeReadOnline() if online else None)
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


def _scene(item):
    from PySide6.QtCore import QPointF

    return item.mapToScene(QPointF(0, 0))


def _rows(view):
    """The rows the list has drawn, by object name (pooled ones left out)."""
    content = view.property("contentItem")
    return {c.objectName(): c for c in content.childItems()
            if c.objectName().startswith("chapterRow_") and c.property("visible")}


def _wait_rows(qtbot, view, number):
    qtbot.waitUntil(lambda: len(_rows(view)) >= number, timeout=2000)


def _one(named_items, item, name):
    (found,) = named_items(item, name)
    return found


def _key(quick_window, key, modifier=None):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    QTest.keyClick(quick_window.window, key, modifier or Qt.KeyboardModifier.NoModifier)


def _activate(qtbot, quick_window):
    window = quick_window.window
    window.requestActivate()
    qtbot.waitUntil(window.isActive, timeout=2000)


def _click(quick_window, item):
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtTest import QTest

    centre = item.mapToScene(QPointF(item.property("width") / 2, item.property("height") / 2))
    QTest.mouseClick(quick_window.window, Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier, centre.toPoint())


def _key_at(series, index):
    return series.vm._chapters._model.get(index)["key"]


def _wait_laid_out(qtbot, find, page, rows):
    """Waits until the page's content has grown to hold ``rows`` rows."""
    scroller = find(page, "pageScroller")
    frame = find(page, "chapterList")
    qtbot.waitUntil(lambda: scroller.property("contentHeight")
                    > frame.property("frameTop") + rows * PITCH, timeout=2000)


def _show_row(qtbot, series, find, page, index):
    """Scrolls the page so row ``index`` is in view; returns the row."""
    scroller = find(page, "pageScroller")
    frame = find(page, "chapterList")
    view = find(page, "chapterRows")
    top = frame.property("frameTop") + index * PITCH
    scroller.setProperty("contentY", max(0.0, min(scroller.property("maxContentY"), top - 120)))
    name = "chapterRow_" + _key_at(series, index)
    qtbot.waitUntil(lambda: name in _rows(view), timeout=2000)
    row = _rows(view)[name]
    viewport_top = _scene(scroller).y()

    def in_view():
        y = _scene(row).y()
        return y >= viewport_top and y + 56 <= viewport_top + scroller.property("height")

    qtbot.waitUntil(in_view, timeout=2000)
    return row


def _scroll_to_end(qtbot, scroller, item):
    """Scrolls to the end of the page (again while the page grows) until
    ``item`` is in view."""
    def shown():
        scroller.setProperty("contentY", scroller.property("maxContentY"))
        y = _scene(item).y()
        top = _scene(scroller).y()
        return top <= y and y + item.property("height") <= top + scroller.property("height")

    qtbot.waitUntil(shown, timeout=2000)


# 25
def test_collapsed_list(qtbot, page, quick_window, find, assert_quiet):
    frame = find(page, "chapterList")
    view = find(page, "chapterRows")
    _wait_rows(qtbot, view, 12)
    assert frame.property("count") == 12
    assert frame.property("height") == pytest.approx(12 * PITCH - 2)
    rows = sorted(_rows(view).values(), key=lambda r: r.property("y"))
    assert len(rows) == 12
    assert [r.property("y") for r in rows[:3]] == pytest.approx([0, 58, 116])
    assert all(r.property("height") == pytest.approx(56) for r in rows)
    assert rows[0].objectName() == "chapterRow_40"
    main = find(page, "detailMain")
    assert rows[0].property("width") == pytest.approx(main.property("width"), abs=1)
    assert _scene(rows[0]).x() == pytest.approx(319, abs=1)
    assert_quiet(quick_window)


# 26
@pytest.mark.parametrize("count", [400])
def test_long_list_builds_only_the_rows_in_view(qtbot, page, series, quick_window, find,
                                               assert_quiet):
    series.vm._chapters.toggleAll()
    frame = find(page, "chapterList")
    view = find(page, "chapterRows")
    scroller = find(page, "pageScroller")
    qtbot.waitUntil(lambda: frame.property("count") == 400, timeout=2000)
    assert frame.property("height") == pytest.approx(400 * PITCH - 2)
    _wait_laid_out(qtbot, find, page, 400)
    _wait_rows(qtbot, view, 1)
    limit = scroller.property("height") / PITCH + 12
    assert len(_rows(view)) <= limit

    scroller.setProperty("contentY", scroller.property("contentY") + 5000)
    content_y = scroller.property("contentY")
    frame_top = frame.property("frameTop")
    index = math.floor((content_y - frame_top) / PITCH)
    name = f"chapterRow_{400 - index}"
    qtbot.waitUntil(lambda: name in _rows(view), timeout=2000)
    expected = _scene(scroller).y() + frame_top + index * PITCH - content_y
    qtbot.waitUntil(lambda: abs(_scene(_rows(view)[name]).y() - expected) <= 1, timeout=2000)
    assert _scene(_rows(view)[name]).y() == pytest.approx(expected, abs=1)
    assert len(_rows(view)) <= limit
    assert_quiet(quick_window)


# 27
def test_row_anatomy(qtbot, page, series, quick_window, find, named_items, assert_quiet):
    row = _show_row(qtbot, series, find, page, 0)  # chapter 40: on disk, unread, dated
    assert row.property("kind") == "unread"
    mark = _one(named_items, row, "chapterMark")
    assert _scene(mark).x() == pytest.approx(331, abs=1)
    assert mark.property("width") == pytest.approx(16)
    assert _scene(_one(named_items, row, "chapterTexts")).x() == pytest.approx(359, abs=1)
    date = _one(named_items, row, "chapterDate")
    assert date.property("visible") is True
    assert _scene(date).x() + date.property("width") == pytest.approx(921, abs=1)
    slot = _one(named_items, row, "chapterActions")
    assert slot.property("width") == pytest.approx(124, abs=1)
    assert _scene(slot).x() == pytest.approx(933, abs=1)
    chevron = _one(named_items, row, "chapterChevron")
    assert chevron.property("visible") is True
    assert _scene(chevron).x() == pytest.approx(1023, abs=1)
    assert chevron.property("width") == pytest.approx(34)
    assert_quiet(quick_window)


# 28
def test_row_kinds(qtbot, page, series, quick_window, find, named_items, assert_quiet):
    from PySide6.QtGui import QColor

    current = _show_row(qtbot, series, find, page, 1)  # chapter 39
    assert current.property("kind") == "current"
    fill = _one(named_items, current, "chapterRowFill").property("color")
    # accentSoft of the dark scheme (the tests' default theme).
    assert fill.name(QColor.NameFormat.HexArgb).lower() == "#24a3c985"
    assert _one(named_items, current, "chapterContinue").property("visible") is True

    read = _show_row(qtbot, series, find, page, 2)  # chapter 38
    assert (read.property("kind"), read.property("mark")) == ("read", "read")
    assert _one(named_items, read, "chapterChevron").property("visible") is True

    chapters_vm = series.vm._chapters
    chapters_vm._on_queued({"task_id": "Berserk:37", "title": "Berserk", "chapter": "37"})
    chapters_vm._on_progress({"task_id": "Berserk:36", "current": 3, "total": 10})
    queued = _show_row(qtbot, series, find, page, 3)
    busy = _one(named_items, queued, "chapterBusy")
    qtbot.waitUntil(lambda: busy.property("visible") is True, timeout=2000)
    assert busy.property("text") == "Queued"
    downloading = _show_row(qtbot, series, find, page, 4)
    busy = _one(named_items, downloading, "chapterBusy")
    qtbot.waitUntil(lambda: busy.property("text") == "30%", timeout=2000)
    assert _one(named_items, downloading, "chapterChevron").property("visible") is False
    assert_quiet(quick_window)


# 29
def test_clicking_a_downloaded_row_opens_it(qtbot, page, series, quick_window, find,
                                            assert_quiet):
    _activate(qtbot, quick_window)
    _click(quick_window, _show_row(qtbot, series, find, page, 0))
    nav = series.nav
    qtbot.waitUntil(lambda: nav.page == "reader", timeout=2000)
    assert (nav.mangaKey, nav.chapter) == ("Berserk", "40")
    assert_quiet(quick_window)


def test_continue_opens_the_current_chapter(qtbot, page, series, quick_window, find,
                                            named_items, assert_quiet):
    _activate(qtbot, quick_window)
    row = _show_row(qtbot, series, find, page, 1)
    _click(quick_window, _one(named_items, row, "chapterContinue"))
    nav = series.nav
    qtbot.waitUntil(lambda: nav.page == "reader", timeout=2000)
    assert (nav.mangaKey, nav.chapter) == ("Berserk", "39")
    assert_quiet(quick_window)


def test_clicking_a_row_not_on_disk_does_nothing(qtbot, page, series, quick_window, find,
                                                 assert_quiet):
    _activate(qtbot, quick_window)
    row = _show_row(qtbot, series, find, page, 5)
    assert row.property("kind") == "remote"
    _click(quick_window, row)  # the tap is handled within the click
    assert series.nav.page == "detail"
    assert_quiet(quick_window)


def _hover(qtbot, quick_window, row):
    """The pointer moves onto the row's centre from just above the row
    (a move that starts on the row may bring no hover)."""
    from PySide6.QtCore import QPointF
    from PySide6.QtTest import QTest

    half = row.property("width") / 2
    above = row.mapToScene(QPointF(half, -8))
    centre = row.mapToScene(QPointF(half, row.property("height") / 2))
    QTest.mouseMove(quick_window.window, above.toPoint())
    qtbot.wait(50)
    QTest.mouseMove(quick_window.window, centre.toPoint())
    qtbot.wait(50)


def _fill_alpha(named_items, row):
    return _one(named_items, row, "chapterRowFill").property("color").alpha()


@pytest.mark.parametrize("online", [True])
def test_a_row_that_reads_online_opens_on_click(qtbot, page, series, quick_window, find,
                                                named_items, assert_quiet):
    _activate(qtbot, quick_window)
    row = _show_row(qtbot, series, find, page, 5)  # chapter 35
    assert (row.property("kind"), row.property("subLine"), row.property("canOpen")) == (
        "remote", "New · reads online", True)
    assert _one(named_items, row, "chapterDownload").property("visible") is True
    assert _one(named_items, row, "chapterChevron").property("visible") is False
    _hover(qtbot, quick_window, row)
    qtbot.waitUntil(lambda: _fill_alpha(named_items, row) > 0, timeout=2000)
    _click(quick_window, row)
    nav = series.nav
    qtbot.waitUntil(lambda: nav.page == "reader", timeout=2000)
    assert (nav.mangaKey, nav.chapter) == ("Berserk", "35")
    assert_quiet(quick_window)


@pytest.mark.parametrize("online", [True])
def test_enter_opens_a_row_that_reads_online(qtbot, page, series, quick_window, find,
                                             named_items, assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    view = find(page, "chapterRows")
    chips = sorted(named_items(page, "chapterChip"), key=lambda c: _scene(c).x())
    chips[-1].forceActiveFocus(Qt.FocusReason.TabFocusReason)
    _key(quick_window, Qt.Key.Key_Tab)
    qtbot.waitUntil(lambda: view.property("activeFocus") is True, timeout=2000)
    for _ in range(5):
        _key(quick_window, Qt.Key.Key_Down)
    assert view.property("currentIndex") == 5
    _key(quick_window, Qt.Key.Key_Return)
    qtbot.waitUntil(lambda: series.nav.page == "reader", timeout=2000)
    assert series.nav.chapter == "35"
    assert_quiet(quick_window)


def test_a_row_not_on_disk_has_no_hover_fill(qtbot, page, series, quick_window, find,
                                             named_items, assert_quiet):
    _activate(qtbot, quick_window)
    row = _show_row(qtbot, series, find, page, 5)
    assert (row.property("subLine"), row.property("canOpen")) == ("New · not downloaded",
                                                                  False)
    _hover(qtbot, quick_window, row)
    assert _fill_alpha(named_items, row) == 0
    assert_quiet(quick_window)


# 30
def test_keyboard(qtbot, page, series, quick_window, find, named_items, assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    view = find(page, "chapterRows")
    # The last filter chip comes just before the list.
    chips = sorted(named_items(page, "chapterChip"), key=lambda c: _scene(c).x())
    chips[-1].forceActiveFocus(Qt.FocusReason.TabFocusReason)
    _key(quick_window, Qt.Key.Key_Tab)
    qtbot.waitUntil(lambda: view.property("activeFocus") is True, timeout=2000)
    for _ in range(3):
        _key(quick_window, Qt.Key.Key_Down)
    assert view.property("currentIndex") == 3

    series.vm._chapters.toggleAll()
    frame = find(page, "chapterList")
    scroller = find(page, "pageScroller")
    qtbot.waitUntil(lambda: frame.property("count") == 40, timeout=2000)
    _wait_laid_out(qtbot, find, page, 40)
    _key(quick_window, Qt.Key.Key_End)
    assert view.property("currentIndex") == 39
    bottom = frame.property("frameTop") + 39 * PITCH + 56
    assert scroller.property("contentY") + scroller.property("height") >= bottom
    qtbot.waitUntil(lambda: "chapterRow_1" in _rows(view), timeout=2000)

    _key(quick_window, Qt.Key.Key_Home)
    assert view.property("currentIndex") == 0
    _key(quick_window, Qt.Key.Key_Return)
    qtbot.waitUntil(lambda: series.nav.page == "reader", timeout=2000)
    assert series.nav.chapter == "40"
    assert_quiet(quick_window)


# 31
def test_sort_menu(qtbot, page, series, quick_window, find, named_items, assert_quiet):
    from PySide6.QtCore import Qt

    _activate(qtbot, quick_window)
    pill = find(page, "chapterSort")
    assert pill.property("text") == "Newest first"
    menu = Menu(page, "chapterSortMenu")
    pill.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    _key(quick_window, Qt.Key.Key_Down)
    menu.wait_open(qtbot, quick_window.window)
    assert len(menu.rows(named_items, "chapterSortChoice")) == 2
    _key(quick_window, Qt.Key.Key_Down)
    _key(quick_window, Qt.Key.Key_Return)
    _wait_closed(qtbot, menu, quick_window.window)
    qtbot.waitUntil(lambda: pill.property("visualFocus") is True, timeout=2000)
    chapters_vm = series.vm._chapters
    assert chapters_vm.property("sort") == "oldest"
    assert pill.property("text") == "Oldest first"
    view = find(page, "chapterRows")
    qtbot.waitUntil(lambda: "chapterRow_1" in _rows(view), timeout=2000)
    assert _key_at(series, 0) == "1"
    assert find(page, "chaptersFooter").property("visible") is False
    assert_quiet(quick_window)


# 32
def test_footer_shows_all_and_fewer(qtbot, page, series, quick_window, find, assert_quiet):
    footer = find(page, "chaptersFooter")
    assert footer.property("visible") is True
    link = find(page, "showAll")
    assert link.property("text") == "Show all 40"
    row = find(page, "chaptersFooterRow")
    centre = _scene(row).x() + row.property("width") / 2
    assert centre == pytest.approx(693, abs=1)

    _activate(qtbot, quick_window)
    scroller = find(page, "pageScroller")
    _scroll_to_end(qtbot, scroller, link)
    _click(quick_window, link)
    frame = find(page, "chapterList")
    qtbot.waitUntil(lambda: frame.property("count") == 40, timeout=2000)
    assert link.property("text") == "Show fewer"

    _scroll_to_end(qtbot, scroller, link)
    _click(quick_window, link)
    qtbot.waitUntil(lambda: frame.property("count") == 12, timeout=2000)
    header = find(page, "chaptersHeader")
    top = _scene(header).y()
    assert top >= _scene(scroller).y() - 1
    assert top + header.property("height") <= _scene(scroller).y() + scroller.property("height")
    assert_quiet(quick_window)


# 33
@pytest.mark.parametrize("count", [0])
def test_empty_series(page, quick_window, find, assert_quiet):
    empty = find(page, "chaptersEmpty")
    assert empty.property("visible") is True
    frame = find(page, "chapterList")
    assert frame.property("visible") is False
    assert frame.property("height") == 0
    assert find(page, "chapterSort").property("visible") is False
    assert find(page, "chaptersFooter").property("visible") is False
    assert_quiet(quick_window)
